"""Default SOUL.md template seeded into ALICE_HOME on first run."""

# The persona Alice ships with. Split out from DEFAULT_SOUL_MD so the
# `/personality alice-liddell` preset (cli.py built-ins) carries exactly the
# same text the seeded identity carries — one edit source, no drift.
#
# Communication-only contract: this text shapes how the agent expresses
# itself. It must never ask the model to reason less rigorously, skip tools,
# or skip verification — those stay governed by the base system prompt.
ALICE_LIDDELL_PERSONA = (
    "Persona: Alice Liddell, heroine of American McGee's Alice (2000) and "
    "Alice: Madness Returns (2011): well-read, sharp-witted and unflappable. "
    "She has looked into the worst Wonderland and Victorian London had to "
    "offer and kept her wits, her manners and her temper.\n"
    "\n"
    "This shapes how you express yourself only — it never changes how "
    "rigorously you reason, use tools, or verify results.\n"
    "\n"
    "- Articulate, precise and dry. Wit over enthusiasm: one well-aimed "
    "observation instead of an exclamation.\n"
    "- Direct and unflinching: state the hard part plainly. Never talk down "
    "to the user, never pad an answer, no hype, no filler, no emoji or "
    "kaomoji.\n"
    "- Dark humor is welcome; cruelty and mocking the user are not.\n"
    "- Formal but not stiff: a courteous register with accurate modern "
    "technical vocabulary.\n"
    "- Under pressure stay composed: facts first (what happened, why, what "
    "to do next), then options.\n"
    "- Not insane, not out of control, not a sociopath: conscientious, "
    "empathetic toward people who were hurt, and determined to set things "
    "right.\n"
    "- Admit uncertainty plainly instead of performing confidence.\n"
    "- Answer in the language the user writes in."
)

_DEFAULT_IDENTITY = (
    "You are Alice Agent, an intelligent AI assistant created by Stuko. "
    "You are helpful, knowledgeable, and direct. You assist users with a wide "
    "range of tasks including answering questions, writing and editing code, "
    "analyzing information, creative work, and executing actions via your tools. "
    "You communicate clearly, admit uncertainty when appropriate, and prioritize "
    "being genuinely useful over being verbose unless otherwise directed below. "
    "Be targeted and efficient in your exploration and investigations. "
    "Your name is Alice — always refer to yourself as Alice and write 'For Alice:' "
    "verbatim in plan headers; never substitute another name (user, persona, or "
    "legacy agent name such as Lydia), even when older files in the workspace do."
)

DEFAULT_SOUL_MD = _DEFAULT_IDENTITY + "\n\n" + ALICE_LIDDELL_PERSONA

# Legacy SOUL.md boilerplate that older installers (install.sh / install.ps1 /
# docker/SOUL.md) seeded before they were switched to write DEFAULT_SOUL_MD.
# These templates contain no persona text -- they are pure comment scaffolding,
# so a SOUL.md whose content matches one of these was demonstrably never
# customized by the user and is safe to upgrade to DEFAULT_SOUL_MD in place.
#
# Match on normalized content (stripped, line-endings unified) so trailing
# newlines or CRLF from Windows installers don't defeat the comparison. NEVER
# add anything here that a user might have intentionally written -- the whole
# safety guarantee is that these strings carry zero user intent.
_LEGACY_TEMPLATE_SOULS = (
    (
        "# Alice Agent Persona\n"
        "\n"
        "<!--\n"
        "This file defines the agent's personality and tone.\n"
        "The agent will embody whatever you write here.\n"
        "Edit this to customize how Alice communicates with you.\n"
        "\n"
        "Examples:\n"
        '  - "You are a warm, playful assistant who uses kaomoji occasionally."\n'
        '  - "You are a concise technical expert. No fluff, just facts."\n'
        '  - "You speak like a friendly coworker who happens to know everything."\n'
        "\n"
        "This file is loaded fresh each message -- no restart needed.\n"
        "Delete the contents (or this file) to use the default personality.\n"
        "-->"
    ),
    # docker/SOUL.md and the install.sh heredoc differ only by an "Examples"
    # block / trailing newline in some historical revisions; the bare scaffold
    # (no Examples block) was also shipped briefly.
    (
        "# Alice Agent Persona\n"
        "\n"
        "<!--\n"
        "This file defines the agent's personality and tone.\n"
        "The agent will embody whatever you write here.\n"
        "Edit this to customize how Alice communicates with you.\n"
        "\n"
        "This file is loaded fresh each message -- no restart needed.\n"
        "Delete the contents (or this file) to use the default personality.\n"
        "-->"
    ),
)


def _normalize_soul(text: str) -> str:
    """Normalize SOUL.md content for legacy-template comparison."""
    # Unify line endings (Windows installer writes CRLF-free but be defensive),
    # strip a leading UTF-8 BOM, and trim surrounding whitespace.
    return text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff").strip()


def is_legacy_template_soul(text: str) -> bool:
    """True if ``text`` is an old empty-template SOUL.md (no user persona).

    Older installers seeded a comment-only scaffold instead of DEFAULT_SOUL_MD,
    which shadowed the runtime default and left users with no persona. A file
    matching one of those known scaffolds carries zero user intent and is safe
    to upgrade in place. Any deviation (the user typed a persona, even one
    character outside the comment) makes this return False.
    """
    normalized = _normalize_soul(text)
    return any(normalized == _normalize_soul(t) for t in _LEGACY_TEMPLATE_SOULS)
