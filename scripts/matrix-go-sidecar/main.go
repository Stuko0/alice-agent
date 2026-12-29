// Alice Agent Matrix Go sidecar.
//
// Replaces the mautrix-python bridge with a small Go service built on
// maunium.net/go/mautrix (mautrix-go). Python talks to it over loopback HTTP:
//
//   GET  /inbound   -> NDJSON stream of normalized Matrix message events
//   POST /send      -> {"room_id": "...", "text": "...", "reply_to": "..."}
//   POST /typing    -> {"room_id": "...", "typing": true}
//   GET  /healthz   -> {"status": "connected", "e2ee": true|false}
//
// All endpoints except /healthz require X-Alice-Sidecar-Token.
package main

import (
	"context"
	"encoding/json"
	"fmt"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"

	_ "github.com/mattn/go-sqlite3"
	"go.mau.fi/util/dbutil"

	"maunium.net/go/mautrix"
	"github.com/rs/zerolog"
	"maunium.net/go/mautrix/crypto"
	"maunium.net/go/mautrix/event"
	"maunium.net/go/mautrix/id"
)

type InboundEvent struct {
	RoomID    string `json:"room_id"`
	EventID   string `json:"event_id"`
	Sender    string `json:"sender"`
	Body      string `json:"body"`
	IsGroup   bool   `json:"is_group"`
	ReplyTo   string `json:"reply_to,omitempty"`
	Timestamp int64  `json:"timestamp"`
}

type SendRequest struct {
	RoomID  string `json:"room_id"`
	Text    string `json:"text"`
	ReplyTo string `json:"reply_to,omitempty"`
}

type TypingRequest struct {
	RoomID string `json:"room_id"`
	Typing bool   `json:"typing"`
}

type Sidecar struct {
	client      *mautrix.Client
	olm         *crypto.OlmMachine
	token       string
	mu          sync.Mutex
	subscribers map[chan InboundEvent]struct{}
	connected   bool
	since       string
}

func newSidecar() (*Sidecar, error) {
	homeserver := os.Getenv("MATRIX_HOMESERVER")
	token := os.Getenv("MATRIX_ACCESS_TOKEN")
	userID := id.UserID(os.Getenv("MATRIX_USER_ID"))
	authToken := os.Getenv("MATRIX_SIDECAR_TOKEN")
	if authToken == "" {
		return nil, fmt.Errorf("MATRIX_SIDECAR_TOKEN is required")
	}
	if homeserver == "" || token == "" {
		return nil, fmt.Errorf("MATRIX_HOMESERVER and MATRIX_ACCESS_TOKEN are required")
	}
	client, err := mautrix.NewClient(homeserver, userID, token)
	if err != nil {
		return nil, err
	}
	if client.UserID == "" {
		whoami, err := client.Whoami(context.Background())
		if err != nil {
			return nil, fmt.Errorf("whoami failed: %w", err)
		}
		client.UserID = whoami.UserID
	}

	s := &Sidecar{
		client:      client,
		token:       authToken,
		subscribers: make(map[chan InboundEvent]struct{}),
	}

	encMode := strings.ToLower(strings.TrimSpace(os.Getenv("MATRIX_ENCRYPTION")))
	if encMode == "required" || encMode == "preferred" {
		storePath := os.Getenv("MATRIX_CRYPTO_STORE")
		if storePath == "" {
			home, _ := os.UserHomeDir()
			storePath = filepath.Join(home, ".alice", "matrix", "crypto.db")
		}
		if err := os.MkdirAll(filepath.Dir(storePath), 0o700); err != nil {
			return nil, err
		}
		db, err := dbutil.NewWithDialect(storePath, "sqlite3")
		if err != nil {
			return nil, fmt.Errorf("open crypto store: %w", err)
		}
		cryptoStore := crypto.NewSQLCryptoStore(db, nil, client.UserID.String(), client.DeviceID, []byte(authToken))
		if err := cryptoStore.DB.Upgrade(context.Background()); err != nil {
			return nil, fmt.Errorf("upgrade crypto store: %w", err)
		}
		logger := zerolog.New(os.Stderr)
		olm := crypto.NewOlmMachine(client, &logger, cryptoStore, nil)
		if err := olm.Load(context.Background()); err != nil {
			return nil, fmt.Errorf("load olm machine: %w", err)
		}
		s.olm = olm
	}
	return s, nil
}

func (s *Sidecar) authorized(r *http.Request) bool {
	return r.Header.Get("X-Alice-Sidecar-Token") == s.token
}

func (s *Sidecar) broadcast(ev InboundEvent) {
	s.mu.Lock()
	defer s.mu.Unlock()
	for ch := range s.subscribers {
		select {
		case ch <- ev:
		default:
		}
	}
}

func (s *Sidecar) handleInbound(w http.ResponseWriter, r *http.Request) {
	if !s.authorized(r) {
		http.Error(w, "unauthorized", http.StatusUnauthorized)
		return
	}
	ch := make(chan InboundEvent, 64)
	s.mu.Lock()
	s.subscribers[ch] = struct{}{}
	s.mu.Unlock()
	defer func() {
		s.mu.Lock()
		delete(s.subscribers, ch)
		s.mu.Unlock()
	}()
	w.Header().Set("Content-Type", "application/x-ndjson")
	w.WriteHeader(http.StatusOK)
	flusher, _ := w.(http.Flusher)
	if flusher != nil {
		flusher.Flush() // send headers so streaming clients connect immediately
	}
	encoder := json.NewEncoder(w)
	for {
		select {
		case <-r.Context().Done():
			return
		case ev := <-ch:
			if err := encoder.Encode(ev); err != nil {
				return
			}
			if flusher != nil {
				flusher.Flush()
			}
		}
	}
}

func (s *Sidecar) handleSend(w http.ResponseWriter, r *http.Request) {
	if !s.authorized(r) {
		http.Error(w, "unauthorized", http.StatusUnauthorized)
		return
	}
	var req SendRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}
	if req.RoomID == "" || req.Text == "" {
		http.Error(w, "room_id and text are required", http.StatusBadRequest)
		return
	}
	content := &event.MessageEventContent{
		MsgType: event.MsgText,
		Body:    req.Text,
	}
	if req.ReplyTo != "" {
		content.RelatesTo = &event.RelatesTo{
			InReplyTo: &event.InReplyTo{EventID: id.EventID(req.ReplyTo)},
		}
	}
	evType := event.EventMessage
	if s.olm != nil {
		encrypted, err := s.olm.EncryptMegolmEvent(context.Background(), id.RoomID(req.RoomID), evType, content)
		if err != nil {
			http.Error(w, fmt.Sprintf("encrypt failed: %v", err), http.StatusInternalServerError)
			return
		}
		content = nil
		evType = event.EventEncrypted
		// Send encrypted payload via the generic event path.
		resp, err := s.client.SendMessageEvent(context.Background(), id.RoomID(req.RoomID), evType, encrypted)
		if err != nil {
			http.Error(w, err.Error(), http.StatusBadGateway)
			return
		}
		_ = resp
		writeJSON(w, map[string]any{"ok": true})
		return
	}
	resp, err := s.client.SendMessageEvent(context.Background(), id.RoomID(req.RoomID), evType, content)
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	writeJSON(w, map[string]any{"ok": true, "event_id": resp.EventID})
}

func (s *Sidecar) handleTyping(w http.ResponseWriter, r *http.Request) {
	if !s.authorized(r) {
		http.Error(w, "unauthorized", http.StatusUnauthorized)
		return
	}
	var req TypingRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}
	timeout := time.Duration(0)
	if req.Typing {
		timeout = 15 * time.Second
	}
	_, err := s.client.UserTyping(context.Background(), id.RoomID(req.RoomID), req.Typing, timeout)
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	writeJSON(w, map[string]any{"ok": true})
}

func writeJSON(w http.ResponseWriter, payload any) {
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(payload)
}

func (s *Sidecar) syncLoop(ctx context.Context) {
	for {
		resp, err := s.client.SyncRequest(ctx, 30000, s.since, "", false, event.PresenceOffline)
		if err != nil {
			if ctx.Err() != nil {
				return
			}
			log.Printf("matrix sync error: %v", err)
			select {
			case <-ctx.Done():
				return
			case <-time.After(2 * time.Second):
			}
			continue
		}
		s.since = resp.NextBatch
		s.mu.Lock()
		s.connected = true
		s.mu.Unlock()
		for roomID, timeline := range resp.Rooms.Join {
			for _, raw := range timeline.Timeline.Events {
				if raw.Type != event.EventMessage {
					continue
				}
				if err := raw.Content.ParseRaw(event.EventMessage); err != nil {
					continue
				}
				content := raw.Content.AsMessage()
				if content == nil {
					continue
				}
				if content.MsgType != event.MsgText && content.MsgType != event.MsgNotice {
					continue
				}
				replyTo := ""
				if content.RelatesTo != nil && content.RelatesTo.InReplyTo != nil {
					replyTo = content.RelatesTo.InReplyTo.EventID.String()
				}
				s.broadcast(InboundEvent{
					RoomID:    roomID.String(),
					EventID:   raw.ID.String(),
					Sender:    raw.Sender.String(),
					Body:      content.Body,
					IsGroup:   !strings.HasPrefix(roomID.String(), "!"),
					ReplyTo:   replyTo,
					Timestamp: raw.Timestamp,
				})
			}
		}
	}
}

func main() {
	s, err := newSidecar()
	if err != nil {
		log.Fatal(err)
	}
	port := os.Getenv("MATRIX_SIDECAR_PORT")
	if port == "" {
		port = "8790"
	}
	mux := http.NewServeMux()
	mux.HandleFunc("/healthz", func(w http.ResponseWriter, r *http.Request) {
		s.mu.Lock()
		connected := s.connected
		s.mu.Unlock()
		writeJSON(w, map[string]any{
			"status":    map[bool]string{true: "connected", false: "connecting"}[connected],
			"e2ee":      s.olm != nil,
			"user_id":   s.client.UserID.String(),
		})
	})
	mux.HandleFunc("/inbound", s.handleInbound)
	mux.HandleFunc("/send", s.handleSend)
	mux.HandleFunc("/typing", s.handleTyping)

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	go s.syncLoop(ctx)
	log.Printf("Matrix Go sidecar listening on 127.0.0.1:%s", port)
	log.Fatal(http.ListenAndServe("127.0.0.1:"+port, mux))
}
