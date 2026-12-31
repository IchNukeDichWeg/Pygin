"""
stockfish_engine.py
===================
A Stockfish opponent that exposes the same ``Engine`` API the project's runners
(``match.py`` / ``battle_worker.py``) expect, by driving the Stockfish binary
directly over UCI (no third-party package, so it works under CPython and PyPy).

Use it to get an ABSOLUTE strength estimate: play your engine against Stockfish
capped at a target Elo and see where it crosses 50%.

    STOCKFISH_ELO=1500 python3 match.py engine.py stockfish_engine.py
    STOCKFISH_ELO=1800 python3 match.py engine.py stockfish_engine.py
    ...bracket until ~50%; that's roughly your engine's rating.

Config (env vars or edit the defaults):
    STOCKFISH_ELO    target Elo, clamped to Stockfish's 1320..3190  (default 2500)
                     0 (or negative) = FULL STRENGTH, no limit (for odds matches)
    STOCKFISH_SKILL  skill level 0..20 INSTEAD of Elo, if set (weaker than 1320)
    STOCKFISH_PATH   path to the binary (else auto-detected)
"""

import os
import subprocess

import chess

# Which Stockfish plays. A VISIBLE in-file pin, not an environment gate.
#
# WHY THIS EXISTS. Stockfish 19 shipped 2026-09-05 at up to +44 Elo over 18 and
# `brew upgrade` replaced the binary AND deleted the old Cellar copy. Every odds
# rung, the whole f2/h2 series and any strength figure this project has ever
# published was measured against 18, and a number measured against 19 does NOT
# pool with one measured against 18 -- it is a different opponent, not a newer
# version of the same one.
#
# None  -> whatever the search below finds (currently Stockfish 19).
# a path -> that binary, "~" expanded. SF18 was preserved before the upgrade at
#           ~/.local/bin/stockfish18; set SF_BINARY to it to extend the existing
#           series rather than start a new one.
#
# Whichever plays, its `id name` is recorded in the campaign state file and in
# the instrument key, so a swap fires the CONFIG-CHANGED diff instead of
# silently re-basing the yardstick.
SF_BINARY = None

_SF_PATHS = [
    os.path.expanduser(SF_BINARY) if SF_BINARY else "",
    os.environ.get("STOCKFISH_PATH", ""),
    "/opt/homebrew/bin/stockfish", "/usr/local/bin/stockfish",
    "/usr/games/stockfish", "/usr/bin/stockfish", "stockfish",
]
# Plain defaults -- no environment reads. Hosts that need a different value
# set the module global before constructing (match.py --sf-elo does exactly
# that, in the engine child, before _load_engine runs).
SF_ELO = 3000          # UCI_Elo cap; <= 0 means full strength.
                       # 3000, not the old 2900: v58 scored 65.47% over 333
                       # games at 50+0.50 against the 2900 cap, which puts the
                       # engine ~111 points above it. A cap that far below the
                       # engine spends most of its games already decided, so
                       # the score saturates and stops resolving changes.
                       # ~3000 is near parity at v58 and is where a fixed-cap
                       # yardstick has the most resolution. Raise it again once
                       # the score against this cap clears ~65%.
SF_SKILL = None        # if set, used instead of Elo
SF_THREADS = 1
SF_HASH = 64


def sf_id_name(timeout=10.0):
    """The opponent's OWN version string, e.g. "Stockfish 18".

    Recorded because NOTHING in this project used to record it. Stockfish 19
    shipped 2026-09-05 at up to +44 Elo over 18, so a `brew upgrade` on any box
    silently swaps the opponent for every odds rung and every strength figure,
    with no line in any log or state file able to say the yardstick moved. That
    is the same class of silent instrument drift as the --sf-elo loss, and it is
    the one measurement error this project keeps paying for.

    Returns the string, or None if the binary cannot be reached -- never raises,
    because a provenance field must not be able to stop a run.
    """
    import subprocess
    try:
        p = subprocess.run([_find_sf()], input="uci\nquit\n", capture_output=True,
                           text=True, timeout=timeout)
        for line in p.stdout.splitlines():
            if line.startswith("id name "):
                return line[len("id name "):].strip()
    except Exception:
        pass
    return None


def _find_sf():
    import shutil
    if SF_BINARY:
        # a pinned binary means that binary: without this a missing one was
        # skipped with no word and another Stockfish played the match
        p = os.path.expanduser(SF_BINARY)
        found = p if os.path.isfile(p) else shutil.which(p)
        if not found:
            raise RuntimeError(f"pinned SF_BINARY not found: {SF_BINARY}")
        return found
    for p in _SF_PATHS:
        if p and (os.path.isfile(p) or shutil.which(p)):
            return p if os.path.isfile(p) else shutil.which(p)
    raise RuntimeError("stockfish binary not found (set STOCKFISH_PATH)")


class Engine:
    """UCI-driven Stockfish, wearing the project's Engine interface."""

    MATE_SCORE = 1_000_000
    MATE_THRESHOLD = MATE_SCORE - 1_000

    @property
    def SUPPORTS_CHESS960(self):
        """True only when the binary ADVERTISED UCI_Chess960 in its handshake.
        A UCI engine without it prints castles as e1g1, which a chess960
        board either rejects or reads as a plain king step -- so
        battle_worker refuses a 960 game to it instead. Instance-level, not a
        class constant: uci_engine subclasses drive arbitrary binaries."""
        return bool(getattr(self, "_has_960", False))

    def __init__(self):
        # Attributes the runners read.
        self.use_book = False
        self.pv_uci = True
        self.nodes_searched = 0
        self.last_score = 0          # WHITE's-perspective centipawns
        self.last_wdl = None         # (w, d, l) permille, SIDE-TO-MOVE POV as
                                     # SF prints it -- battle_worker forwards
                                     # it raw, matching score_cp's stm POV
        self.last_depth = 0
        self.last_pv = ""

        self._spawn()

    def _spawn(self):
        self._proc = subprocess.Popen(
            [_find_sf()], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, bufsize=1)
        self._uci_handshake()

    def _ensure_alive(self):
        """Respawn a dead Stockfish rather than poisoning the whole run.

        SF-18 has segfaulted inside its own NNUE eval on this Mac (identical
        crash signature on 2026-08-06 and 2026-08-12, macOS DiagnosticReports,
        long before any harness change) -- rare, upstream, not ours to fix.
        What IS ours: odds.py reuses one SF process per worker for the whole
        campaign, so without this a single segfault turned every remaining
        game in that worker into an instant error -- 950 of 1,000 games died
        that way on 2026-08-12. A respawn costs the crashed game only. The
        wrapper is stateless per move (start position and all moves each
        `go`), so a fresh
        process with a fresh handshake is a correct continuation; only SF's
        hash is lost."""
        if self._proc.poll() is not None:
            self._spawn()

    # -- UCI plumbing ------------------------------------------------- #
    def _send(self, cmd):
        self._proc.stdin.write(cmd + "\n")
        self._proc.stdin.flush()

    def _read_until(self, token):
        """Return all lines up to and incl. the one starting with ``token``."""
        lines = []
        for line in self._proc.stdout:        # blocking readline loop (no select)
            line = line.rstrip("\n")
            lines.append(line)
            if line.split(" ", 1)[0] == token or line.startswith(token):
                break
        return lines

    def _uci_handshake(self):
        self._send("uci")
        opts = self._read_until("uciok")
        # SF >= 12 publishes its own WDL model over UCI. When advertised,
        # every info line carries "wdl W D L" (permille, side-to-move POV)
        # -- SF's own calibration, which match.py's adjudication prefers to
        # any curve fitted here. Guarded on the option list: sending an
        # unknown setoption makes some engines print noise.
        self._has_wdl = any("UCI_ShowWDL" in ln for ln in opts)
        self._has_960 = any("UCI_Chess960" in ln for ln in opts)
        if self._has_wdl:
            self._send("setoption name UCI_ShowWDL value true")
        self._send(f"setoption name Threads value {SF_THREADS}")
        self._send(f"setoption name Hash value {SF_HASH}")
        if SF_SKILL is not None:
            self._send(f"setoption name Skill Level value {int(SF_SKILL)}")
        elif SF_ELO <= 0:
            pass                          # STOCKFISH_ELO=0 -> FULL strength
        else:
            elo = max(1320, min(3190, SF_ELO))
            self._send("setoption name UCI_LimitStrength value true")
            self._send(f"setoption name UCI_Elo value {elo}")
        self._send("isready")
        self._read_until("readyok")
        self._send("ucinewgame")

    # -- Engine API --------------------------------------------------- #
    def new_game(self):
        """A new game starts: the engine empties its hash and histories.
        battle_worker.start_new_game calls it. Until 31.12.2026 ucinewgame
        went out once per process, so an opponent kept its hash from game to
        game, as ours did."""
        self._ensure_alive()
        try:
            self._send("ucinewgame")
            self._send("isready")
            self._read_until("readyok")
        except OSError:                  # it died just now: a fresh process
            self._spawn()                # has nothing to forget

    def get_best_move_timed(self, board, time_limit, max_depth=None):
        return self._go(board, f"movetime {int(time_limit * 1000)}")

    def get_best_move(self, board, depth):
        return self._go(board, f"depth {int(depth)}")

    def get_best_move_clock(self, board, wtime_ms, btime_ms,
                            winc_ms=0, binc_ms=0):
        """FI-88: hand Stockfish the CLOCK and let it budget the move itself.

        Every match this project ran before 2026-07-24 drove SF with
        `go movetime <ms>`, where the ms came from Pygin's OWN
        time_manager -- so SF's time management, one of its better-tuned
        components, never ran. Under `go wtime/btime/winc/binc` it decides
        for itself: more on a critical move, less on a forced one, and it
        can bank time for the endgame.

        Hosts detect this method with hasattr, so an engine WITHOUT it
        (ours -- Pygin has no internal clock manager) keeps the movetime
        path. Callers pass WHITE's and BLACK's clocks, not mover/opponent:
        SF reads the side to move from the position."""
        return self._go(board, f"wtime {max(1, int(wtime_ms))} "
                               f"btime {max(1, int(btime_ms))} "
                               f"winc {max(0, int(winc_ms))} "
                               f"binc {max(0, int(binc_ms))}")

    def _sync_chess960(self, want960):
        """Put the engine PROCESS in the rule set this position needs.

        SF reads castling rights from the FEN either way, but prints (and
        parses) castles as king-takes-rook only with UCI_Chess960 on -- the
        encoding a chess960 board expects back. The known mode is keyed on the
        Popen object rather than kept in a plain flag, so EVERY way a process
        is (re)started -- this class's _spawn, a uci_engine override that
        knows nothing about 960, the crash respawn in _ensure_alive or the
        BrokenPipe retry below -- reads as a fresh process in standard mode.
        Standard chess on a fresh process therefore sends nothing at all,
        exactly as before 960 support existed."""
        if getattr(self, "_c960_proc", None) is not self._proc:
            self._c960_proc, self._c960_mode = self._proc, False
        if want960 == self._c960_mode:
            return
        if want960 and not self.SUPPORTS_CHESS960:
            raise RuntimeError("this UCI engine does not advertise "
                               "UCI_Chess960; it cannot play a 960 position")
        self._send("setoption name UCI_Chess960 value "
                   + ("true" if want960 else "false"))
        self._c960_mode = want960

    @staticmethod
    def _position_cmd(board):
        """The start position plus the game's moves. A bare FEN of the
        current position hides every earlier occurrence from the engine,
        while match.py and odds.py adjudicate a threefold from the whole
        game: the opponent could not see a repetition coming."""
        if not board.move_stack:
            return f"position fen {board.fen()}"
        return (f"position fen {board.root().fen()} moves "
                + " ".join(m.uci() for m in board.move_stack))

    def _go(self, board, limit):
        white_to_move = board.turn == chess.WHITE
        self._ensure_alive()
        want960 = bool(board.chess960)
        try:
            self._sync_chess960(want960)
            self._send(self._position_cmd(board))
        except BrokenPipeError:
            # Died between poll() and the write: respawn once and retry. The
            # fresh process needs its rule set again (_sync_chess960 sees the
            # new Popen and starts from standard mode).
            try:
                self._proc.stdin.close()     # drop the dead pipe's unsent
            except (BrokenPipeError, OSError):   # bytes now, not as noise
                pass                             # when GC flushes them later
            self._spawn()
            self._sync_chess960(want960)
            self._send(self._position_cmd(board))
        self._send(f"go {limit}")
        last_info = None
        bestmove = None
        for line in self._proc.stdout:
            line = line.rstrip("\n")
            if line.startswith("info ") and " pv " in line:
                last_info = line
            elif line.startswith("bestmove"):
                parts = line.split()
                bestmove = parts[1] if len(parts) > 1 else None
                break
        self._parse_info(last_info, white_to_move)
        if not bestmove or bestmove == "(none)":
            return None
        try:
            return chess.Move.from_uci(bestmove)
        except ValueError:
            return None

    def _parse_info(self, info, white_to_move):
        self.nodes_searched = 0
        self.last_depth = 0
        self.last_pv = ""
        self.last_score = 0
        self.last_wdl = None         # reset BEFORE the early return: a move
                                     # with no info line must not inherit the
                                     # previous move's wdl
        if not info:
            return
        toks = info.split()
        for i, t in enumerate(toks):
            if t == "depth":
                self.last_depth = int(toks[i + 1])
            elif t == "nodes":
                self.nodes_searched = int(toks[i + 1])
            elif t == "score":
                kind, val = toks[i + 1], int(toks[i + 2])
                if kind == "cp":
                    stm = val
                else:                                   # mate in `val` MOVES
                    # the project's scores count PLIES to mate: both readers
                    # (odds.py, battle_worker.py) printed a UCI "mate 5" as #3
                    plies = 2 * val - 1 if val > 0 else -2 * val
                    stm = (self.MATE_SCORE - plies) * (1 if val > 0 else -1)
                self.last_score = stm if white_to_move else -stm   # -> WHITE POV
            elif t == "wdl":
                try:
                    self.last_wdl = (int(toks[i + 1]), int(toks[i + 2]),
                                     int(toks[i + 3]))
                except (IndexError, ValueError):
                    self.last_wdl = None
            elif t == "pv":
                self.last_pv = " ".join(toks[i + 1:])
                break

    def __del__(self):
        try:
            self._send("quit")
            self._proc.wait(timeout=1)
        except Exception:
            try:
                self._proc.kill()
            except Exception:
                pass
