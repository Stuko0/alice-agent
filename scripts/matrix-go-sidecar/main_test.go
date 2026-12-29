package main

import (
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func newTestSidecar() *Sidecar {
	return &Sidecar{
		token:       "test-token",
		subscribers: make(map[chan InboundEvent]struct{}),
	}
}

func TestInboundRequiresToken(t *testing.T) {
	s := newTestSidecar()
	req := httptest.NewRequest(http.MethodGet, "/inbound", nil)
	w := httptest.NewRecorder()
	s.handleInbound(w, req)
	if w.Code != http.StatusUnauthorized {
		t.Fatalf("expected 401, got %d", w.Code)
	}
}

func TestSendRequiresRoomAndText(t *testing.T) {
	s := newTestSidecar()
	req := httptest.NewRequest(http.MethodPost, "/send", bytes.NewBufferString(`{"room_id":"!a:example.com","text":""}`))
	req.Header.Set("X-Alice-Sidecar-Token", "test-token")
	w := httptest.NewRecorder()
	s.handleSend(w, req)
	if w.Code != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d", w.Code)
	}
}

func TestBroadcastReachesSubscriber(t *testing.T) {
	s := newTestSidecar()
	ch := make(chan InboundEvent, 1)
	s.mu.Lock()
	s.subscribers[ch] = struct{}{}
	s.mu.Unlock()
	s.broadcast(InboundEvent{RoomID: "!a:example.com", Body: "hello", Sender: "@u:example.com"})
	ev := <-ch
	if ev.Body != "hello" || ev.RoomID != "!a:example.com" {
		t.Fatalf("unexpected event: %+v", ev)
	}
}

func TestInboundStreamsNDJSON(t *testing.T) {
	s := newTestSidecar()
	mux := http.NewServeMux()
	mux.HandleFunc("/inbound", s.handleInbound)
	srv := httptest.NewServer(mux)
	defer srv.Close()

	req, _ := http.NewRequest(http.MethodGet, srv.URL+"/inbound", nil)
	req.Header.Set("X-Alice-Sidecar-Token", "test-token")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatalf("connect: %v", err)
	}
	defer resp.Body.Close()
	for i := 0; i < 100; i++ {
		s.mu.Lock()
		ready := len(s.subscribers) > 0
		s.mu.Unlock()
		if ready {
			break
		}
		time.Sleep(5 * time.Millisecond)
	}
	s.broadcast(InboundEvent{RoomID: "!a:example.com", Body: "hi"})
	var ev InboundEvent
	if err := json.NewDecoder(resp.Body).Decode(&ev); err != nil {
		t.Fatalf("decode: %v", err)
	}
	if ev.Body != "hi" {
		t.Fatalf("unexpected body: %q", ev.Body)
	}
}
