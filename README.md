# KYA-Lens

Distinguishing humans, scripted bots and AI agents in online banking sessions.

Student entry for Problem 2 (Know Your Agent) of the **Agentic AI in BFSI**
hackathon, Techfest IIT Bombay × Perfios. Team: TrueHand.

## Status

Data collection with human volunteers was paused early, so **this repository
contains no participant data of any kind** — no sessions, no events, no
labels, no name/code mapping. It contains only:

- the mock-bank code used to run the study (`kya_bank/`), and
- the design documents written for the competition (`docs/`).

Anyone can run `kya_bank/` themselves to generate their own fictitious
sessions; see `kya_bank/README.md`.

## Contents

```
kya_bank/   Flask mock bank + passive tracker + self-test + export tool
docs/       Competition abstract, desktop-agent prompts and
            collection-day checklist. (The architecture diagram and blank
            consent-form template are binary files and are not in this
            repository.)
```

## Data and privacy

- `kya_bank/` never stores typed text, passwords, or raw IP addresses — see
  `kya_bank/README.md` section 4 for exactly what the tracker records.
- The `data/` folder it creates at runtime (sessions, admin token, IP salt)
  is git-ignored and was never part of this repository.
- The blank consent-form template used for the study was an unsigned
  document; no participant ever appears in it, and it is not included here.

## License

MIT — see `LICENSE`.
