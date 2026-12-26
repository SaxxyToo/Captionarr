# 0014 · Who may open Captionarr

Accepted by the owner · 26 December 2026 · [Issue #226](https://github.com/saxlabdev/Captionarr/issues/226)

**Decision.** There is one administrator, who signs in with a password. A new install can be opened from the computer
itself or through an encrypted proxy or tunnel, and from the home network only after a setting. A session ends after
7 days without use and after 30 days in any case.

**Context.** [Decision 0010](0010-web-ui-threat-model.md) says what a login has to withstand. It left open from where
the pages can be reached, with what one signs in and for how long. The owner chose the first column of each table.

## Options

| From where | This computer, a tunnel or a proxy with HTTPS (chosen) | The home network directly |
| --- | --- | --- |
| Password on the way | encrypted, or never on the network | readable by any device that can listen there |
| Setup | a proxy or a tunnel | none |

The second is possible later, after a setting that names the address, with a warning on the sign-in page.

| With what | Password (chosen) | Passkey |
| --- | --- | --- |
| Works without HTTPS on another device | yes | no |
| New packages | none | at least one |
| Can be guessed or given away | yes | no |

A passkey or a second factor can be added without a change to what is stored now.

| For how long | 7 days without use, 30 at most (chosen) | One day |
| --- | --- | --- |
| Fits | one person at home | a computer that others use too |
| If a session is stolen | useful for longer | useful for a day |

## How it works

The core is [`captionarr/access.py`](../../captionarr/access.py), with nothing but Python's own library.

- **First setup** needs a code of 16 characters (80 bits). It works once and for an hour, and a new one ends the one
  before. The code is looked at before the password, so nobody learns anything without it.
- **The password** has 12 to 1,024 characters and no other rule. It is stored with scrypt, N=2^16, r=8, p=2, which is
  one of the settings that [OWASP](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)
  names. It takes 64 MiB. A higher cost is taken over at the next sign-in.
- **Wrong passwords:** five are free. Then each try waits 1, 2, 4, 8, 16 and at most 30 seconds, for everybody together,
  because an address can be forged. A try is counted before it is looked at. The server computes
  one password at a time.
- **A session** is 32 random bytes. Each has a key of its own that has to come along with a change. Sensitive changes
  ask for the password again after 10 minutes. A page that only listens does not keep its session open.
- **`access.db`** stands beside `state.db` and holds hashes only. Its owner alone can read it. If a disk does not allow
  that, or if the file belongs to another user, Captionarr refuses to use it. A backup leaves it out, so a restored
  library needs a new setup, and the restore says so.
- **Behind a proxy** its `https://` address is named at the start. Only this name and `127.0.0.1` are answered. The
  cookie there can only be sent with HTTPS, and has a name that no other computer name can set.
- **In a container** the interface listens on the container's address, and `compose.yaml` publishes the port on
  `127.0.0.1`. The container has the library but neither media nor models.
- **A forgotten password:** `python3 -m captionarr.access FOLDER reset` removes the administrator, ends every session
  and prints a new code. Whoever can run it can read the library anyway.

## Limits

- **Somebody who can reach the page and keeps guessing can keep the owner from signing in** for as long as they go on.
  Open sessions go on working. A proxy or a firewall is the remedy.
- A simple password of 12 characters is accepted. There is no list of common passwords.
- Whoever holds the cookie of a session is the administrator until it ends. A browser sends it to every program on the
  same computer name, whatever the port, so another web program there could read it.
- At `http://127.0.0.1` the cookie is not limited to HTTPS, because Safari would not send it.
- Whoever changes `compose.yaml` to publish the port in the network sends the password there readable. Captionarr cannot
  see this from inside the container. It answers only to its own names, but that stops browsers, not programs.
- If the clock is set back by more than a minute, sessions and codes that then lie ahead of it end, and
  the wait after wrong passwords ends too.

## Risk and going back

A mistake here shows a private library to somebody else. So a real one is opened only by an option, after another kind of
agent has reviewed the login and the owner has agreed. Going back is removing `access.py`, its use in `web.py` and `access.db`; `state.db` does not change.

Look at this again if there is ever more than one user, or if the pages are to be reachable from the internet.
