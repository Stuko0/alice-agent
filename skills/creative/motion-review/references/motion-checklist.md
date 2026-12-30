# Motion checklist

Good motion clarifies state changes, reduces loading anxiety, shows continuity
between surfaces, gives controls tactility, and stays subtle. Bad motion loops
without purpose, delays the user, calls attention to itself, or hides poor
hierarchy.

- [ ] Each animated property is enumerated (no `transition: all`) and preferably
      `transform` / `opacity`.
- [ ] Micro-feedback: 100–150 ms, `ease-out`; surface transitions: 150–250 ms,
      `ease-in-out`; UI controls ≤ 300 ms.
- [ ] No infinite loops unless the user opted into an ambient effect.
- [ ] `@media (prefers-reduced-motion: reduce)` disables non-essential motion
      without hiding content or breaking state changes.
- [ ] Focus and keyboard navigation remain visible (`:focus-visible`).
- [ ] Loading states do not block interaction longer than the network wait.
