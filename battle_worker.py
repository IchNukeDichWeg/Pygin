"""
battle_worker.py
================
Subprocess worker for the Engine Battle GUI (``engine_battle.py``).

Each engine in a battle runs in its OWN operating-system process, spawned by the
GUI. Running engines out-of-process means

* a crashing engine cannot take the GUI down with it, and
* a hung or runaway search can be force-killed (``Process.terminate``) so the
  Depth-mode safety cap and the Time-mode watchdog can actually be enforced.

Communication is a tiny pickled-object protocol over a ``multiprocessing.Pipe``
-- this is deliberately *not* UCI; the GUI manages everything directly.

The worker loads a user-supplied engine ``.py`` file by path and expects the
``Engine`` class API used throughout this project::

    Engine().get_best_move(board, depth)                    -> chess.Move | None
    Engine().get_best_move_timed(board, seconds, max_depth)  -> chess.Move | None

with the attributes ``nodes_searched`` / ``last_score`` / ``last_depth`` (and the
constants ``MATE_SCORE`` / ``MATE_THRESHOLD``) populated after each search.

Protocol
--------
parent -> worker:
    ("move", fen, mode, value, max_depth)   mode in {"time", "depth"}
                                            value = milliseconds (time) or plies
                                            FI-88: in CLOCK mode "time" carries
                                            (budget_ms, wtime, btime, winc, binc)
                                            -- clock-managing engines (Stockfish)
                                            use the clocks, ours the budget
                                            fen may also be (start_fen, [ucis])
                                            -- the game's full move history, so
                                            the engine's repetition detection
                                            works (a bare FEN leaves it blind
                                            to game-level threefolds)
                                            A "960:" prefix on the FEN marks a
                                            Chess960 game (board_from_fen);
                                            an engine without
                                            SUPPORTS_CHESS960 refuses it
    ("quit",)
worker -> parent:
    ("ready",)                  sent once, after the engine loads successfully
    ("fatal", traceback_str)    engine file failed to import / instantiate
    ("ok", result_dict)         a move was found
    ("error", traceback_str)    the engine raised while searching

result_dict keys: uci, depth, nodes, time_ms, nps, wdl, score_cp (side-to-move POV,
or None for a mate score), mate (signed full-moves, or None), info (a
synthesized UCI-style "info ..." string for the battle log).
"""

import hashlib
import os
import sys
import re
import importlib.util
import time
import traceback


# Chess960 travels WITH the opening FEN as a "960:" prefix, so every message
# shape (schedule tuples, move requests, result dicts) stays what it was and
# no hop can drop the rule set on the way: a 960 FEN rebuilt as standard chess
# loses its castling rights and misreads every king-takes-rook castle.
CHESS960_PREFIX = "960:"


def board_from_fen(fen):
    """chess.Board for an opening FEN, honouring the "960:" marker."""
    import chess
    if fen.startswith(CHESS960_PREFIX):
        return chess.Board(fen[len(CHESS960_PREFIX):], chess960=True)
    return chess.Board(fen)


def plain_fen(fen):
    """The FEN with any Chess960 marker stripped (PGN headers, logs)."""
    return fen[len(CHESS960_PREFIX):] if fen.startswith(CHESS960_PREFIX) else fen


def _load_engine(path, module_overrides=None):
    """Import an engine .py file by path and return a fresh Engine() instance.

    `module_overrides` is applied to the module's globals BETWEEN import and
    construction -- stockfish_engine reads SF_ELO in Engine.__init__, so an
    override set afterwards would arrive too late. Only names the module
    already defines are set, so passing SF_ELO to a non-Stockfish engine is a
    no-op rather than an error."""
    spec = importlib.util.spec_from_file_location("battle_engine_mod", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load a Python module from {path!r}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not hasattr(module, "Engine"):
        raise AttributeError(f"{path!r} does not define an `Engine` class")
    for k, v in (module_overrides or {}).items():
        if v is not None and hasattr(module, k):
            setattr(module, k, v)
    eng = module.Engine()
    try:
        # T-21: the module is never registered in sys.modules (every engine
        # loads under the same spec name), so a caller cannot look it up to
        # read back what it resolved. Hand it over with the instance.
        eng._source_module = module
    except Exception:
        pass                    # engine with __slots__: the report degrades
    return eng


def start_new_game(engine):
    """Empty what `engine` carries from one game to the next, the hash too.

    An engine process plays many games. Until 31.12.2026 a match only wiped
    the kept history tables, so every game started with the hash of the games
    before it: with a 24 MB table at depth 15, up to 34% of the slots at move
    20 still belonged to older games. A UCI host clears both at ucinewgame.
    The two attributes are optional: an engine that has neither is left
    alone."""
    reset = getattr(getattr(engine, "_lib", None), "cs_tt_reset", None)
    if reset is not None:
        reset()
    if hasattr(engine, "new_game"):
        engine.new_game()


def _format_info(depth, score_cp, mate, nodes, nps, time_ms):
    """Build a UCI-style 'info ...' line for the per-move log."""
    score = f"mate {mate}" if mate is not None else f"cp {score_cp}"
    return (f"info depth {depth} score {score} nodes {nodes} "
            f"nps {nps} time {time_ms}")


def _resolve_net(path, engine_py):
    """Absolute path to a relative NNUE_FILE, trying every root that can be right.

    cengine resolves NNUE_FILE against ITS OWN directory, so for a shim living
    in NNUE/shims/ the REPO ROOT is authoritative, not the shim's directory.
    Resolving against the shim's directory made every shim A/B print "NNUE ON
    but net missing" for a net that had loaded fine -- all four runs of the
    2026-08-28 campaign say it, and the results are valid. A frozen
    "Old Engine/<N>" snapshot ships its own cengine and climbs back out with
    "../../", so the engine's own directory has to be tried as well. Whichever
    candidate exists is the one the engine actually loaded; if neither does,
    return the first so the caller reports a missing net against a sane path.
    """
    if os.path.isabs(path):
        return path
    roots = []
    if engine_py:
        roots.append(os.path.dirname(os.path.abspath(engine_py)))
    roots.append(os.path.dirname(os.path.abspath(__file__)))
    cands = [os.path.join(r, path) for r in roots]
    return next((c for c in cands if os.path.isfile(c)), cands[0])


def describe_nnue(engine, engine_py=None):
    """What net, if any, this engine will actually play with.

    Returns {"on", "net", "hash", "missing"} for ANY engine, including ones
    with no NNUE support at all (a Stockfish wrapper, an old snapshot), so
    callers can ask unconditionally.

    The hash is the point. A net's filename already carries its content hash
    by convention, but a filename can be edited and a file can be replaced;
    hashing what was actually loaded is the only version of this that cannot
    lie. Two A/B tranches run against different nets are different
    experiments, and without this there was nothing in the log to say so.
    """
    out = {"on": False, "net": None, "hash": None, "missing": False}
    try:
        if not bool(getattr(engine, "USE_NNUE", False)):
            return out
    except Exception:
        return out
    out["on"] = True
    path = getattr(engine, "NNUE_FILE", None)
    if not path:
        out["missing"] = True
        return out
    if not os.path.isabs(path):
        # Against the ENGINE MODULE's directory, which is what cengine's own
        # loader uses (_DIR). Resolving against this file instead made an
        # "Old Engine/<N>" snapshot -- whose NNUE_FILE climbs out with
        # "../../" -- report "net missing" in the summary while the header,
        # which scans the source, resolved it correctly. Same engine, two
        # answers in one run, and the engine had the net loaded all along.
        # engine_py is passed by the caller, which always knows it. Deriving
        # it from type(engine).__module__ does NOT work: the worker loads
        # engines under a unique spec name and never registers them in
        # sys.modules, so the lookup silently returns None.
        base = engine_py or getattr(
            sys.modules.get(type(engine).__module__, None), "__file__", None)
        path = _resolve_net(path, base)
    out["net"] = os.path.basename(path)
    if not os.path.isfile(path):
        out["missing"] = True
        return out
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    out["hash"] = h.hexdigest()[:12]
    return out


def describe_nnue_source(engine_py):
    """describe_nnue() without loading the engine -- a text scan of its source.

    Needed where the engine object is not available: a parent process that
    only knows paths, or any caller that must not import a second
    differently-configured engine into itself (this repo's one-process-one-
    config .so rule). Conservative by construction: if the scan finds
    nothing it reports NNUE off, which is the same thing a caller would
    print for an engine that genuinely has none."""
    out = {"on": False, "net": None, "hash": None, "missing": False}
    try:
        src = open(engine_py, encoding="utf-8", errors="replace").read()
    except OSError:
        return out
    # A toggle shim subclasses the root cengine.Engine and names only its
    # toggle, so the net (and USE_NNUE) come from there. 74 of 123 shims read
    # as hand-crafted before this, which also picked the wrong WDL model.
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cengine.py")
    parent = None
    if (re.search(r"^\s*(?:import cengine\b|from cengine import\b)", src, re.M)
            and os.path.abspath(engine_py) != root):
        parent = describe_nnue_source(root)
    if not re.search(r"USE_NNUE\s*=\s*True", src):
        if parent is None or re.search(r"USE_NNUE\s*=\s*False", src):
            return out
        if not re.search(r"^\s*NNUE_FILE\s*=", src, re.M):
            return parent
        if not parent["on"]:
            return out
    out["on"] = True
    # NNUE_FILE is written either as ONE literal (the A/B shims) or as an
    # os.path.join(...) of pieces over several lines, which cengine.py and
    # every Old Engine snapshot use. The old single-literal pattern could not
    # see the join form, so it reported "NNUE ON but net missing" for engines
    # whose net was loaded fine -- and this same scan picks the WDL family in
    # match.py, so the miss also chose the wrong model for adjudication.
    # Bounded slice, then take quoted pieces up to and including the one that
    # ends in .nnue. Deliberately NOT a multi-line regex: a pattern spanning
    # newlines backtracks catastrophically on a 5,000-line source when it does
    # not match, which hangs the scan instead of failing it.
    # Anchored at line start so `self.NNUE_FILE` inside the loader cannot win:
    # a plain rfind lands there, 250 lines past the assignment, and finds no
    # literal. Last match, so a subclass shim overriding the default wins.
    hits = list(re.finditer(r"^\s*NNUE_FILE\s*=", src, re.M))
    i = hits[-1].start() if hits else -1
    parts = []
    if i >= 0:
        for piece in re.findall(r'["\']([^"\']+)["\']', src[i:i + 400]):
            parts.append(piece)
            if piece.endswith(".nnue"):
                break
        else:
            parts = []          # no .nnue in range: treat as unset
    if not parts:
        if parent is not None and parent["on"] and i < 0:
            return parent       # USE_NNUE = True alone: the inherited net
        out["missing"] = True
        return out
    path = _resolve_net(os.path.join(*parts), engine_py)
    out["net"] = os.path.basename(path)
    if not os.path.isfile(path):
        out["missing"] = True
        return out
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    out["hash"] = h.hexdigest()[:12]
    return out


def nnue_label(info):
    """One-line human form of describe_nnue(), or None when NNUE is off."""
    if not info or not info.get("on"):
        return None
    if info.get("missing"):
        return f"NNUE ON but net missing ({info.get('net') or 'no path set'})"
    return f"{info['net']}  (sha {info['hash']})"


def engine_worker(conn, engine_path, use_book, pv_uci=False, book_path=None,
                  smp=1, sf_elo=None):
    """Process entry point: load the engine, then serve move requests forever."""
    import chess  # imported only in the child process
    import signal

    # Ctrl-C reaches the whole foreground process GROUP, so this child gets a
    # SIGINT of its own. Handling it here is pure noise: KeyboardInterrupt is a
    # BaseException, so the `except Exception` around the search below does NOT
    # catch it -- an interrupt landing mid-search escaped engine_worker and
    # multiprocessing printed a full traceback per engine process. Ignore it and
    # let the parent drive shutdown (quit message / terminate()), which is the
    # only shutdown path that also frees the SMP pool at the bottom of this file.
    try:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        # match.py ignores SIGTERM in its final block and then starts the two
        # engines of the closing calibration. "Ignore" is inherited, so
        # terminate() could not end them: kill() waited its 2 s per engine
        # and left the process alive. The default action ends it.
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
    except (ValueError, OSError):
        pass                     # not the main thread / platform without SIGINT

    try:
        # Config reaches this child as ARGUMENTS, not through the environment.
        engine = _load_engine(
            engine_path,
            {"SF_ELO": None if sf_elo is None else int(sf_elo),
             "SMP_WORKERS": int(smp)})
        try:
            engine.smp_workers = min(512, max(1, int(smp)))   # csearch CS_MAX_THREADS
        except Exception:
            pass            # engine without SMP support: fine
        try:
            engine.use_book = use_book
        except Exception:
            pass            # engine may not expose a book; that is fine
        if book_path:
            # Per-engine book override (match.py --book1/--book2): naming a
            # book implies wanting it, so it also turns use_book on. Must be
            # set BEFORE the first probe -- the reader resolves lazily and
            # honours engine.book_path first.
            try:
                engine.book_path = book_path
                engine.use_book = True
            except Exception:
                pass        # engine without a book attribute: ignore
        try:
            engine.pv_uci = pv_uci      # PV log format (SAN vs UCI)
        except Exception:
            pass            # older engines may not expose it; fine
        # T-21: report the EFFECTIVE options this child actually resolved, so
        # --dry-run can prove the config crossed the spawn boundary instead of
        # printing the parent's intention. Third element, because the "ready"
        # payload was already documented as tolerating absence -- an older
        # worker simply sends two and the reader falls back.
        # smp is read from the INSTANCE, never the module: cengine carries
        # SMP_WORKERS as a CLASS attribute, so a module override silently does
        # nothing and would report a number the engine is not using.
        eff = {"sf_elo": None, "smp": getattr(engine, "smp_workers", None),
               "use_book": getattr(engine, "use_book", None),
               "book_path": getattr(engine, "book_path", None)}
        _mod = getattr(engine, "_source_module", None)
        if _mod is not None and hasattr(_mod, "SF_ELO"):
            eff["sf_elo"] = _mod.SF_ELO         # only Stockfish defines one
        conn.send(("ready", describe_nnue(engine, engine_path), eff))
    except Exception:
        conn.send(("fatal", traceback.format_exc()))
        return

    mate_score = int(getattr(engine, "MATE_SCORE", 1_000_000))
    mate_threshold = int(getattr(engine, "MATE_THRESHOLD", mate_score - 1_000))
    _last_game = [None, 0]     # (start FEN, move count) of the last request

    while True:
        try:
            msg = conn.recv()
        except (EOFError, KeyboardInterrupt, BrokenPipeError, OSError):
            break                        # parent closed the pipe -- exit quietly
        if not msg or msg[0] == "quit":
            break
        if msg[0] == "calibrate":
            # --nodes mode (opt-in): measure this build's bench NPS once so
            # match.py can scale per-side node budgets -- fixed nodes would
            # otherwise systematically flatter NPS-costly candidates (house
            # pricing ~1 Elo per 1%% NPS). Same 6-FEN suite as cuci's bench
            # (duplicated here: this worker must not import cuci for
            # arbitrary engine paths), book/tb/threads forced off like
            # run_bench, cold TT per position where the engine exposes one.
            _CAL_FENS = [
                "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
                "r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 3 3",
                "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10",
                "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
                "8/2k5/3p4/p2P1p2/P2P1P2/8/8/4K3 w - - 0 1",
                "r2q1rk1/pP1p2pp/Q4n2/bbp1p3/Np6/1B3NBn/pPPP1PPP/R3K2R b KQ - 0 1",
            ]
            try:
                sv = (getattr(engine, "use_book", False),
                      getattr(engine, "use_tb", False),
                      getattr(engine, "smp_workers", 1))
                try:
                    engine.use_book = engine.use_tb = False
                    engine.smp_workers = 1
                except Exception:
                    pass
                tot_nodes, t0 = 0, time.perf_counter()
                for _f in _CAL_FENS:
                    try:
                        engine._lib.cs_tt_reset()
                    except Exception:
                        pass
                    engine.get_best_move(chess.Board(_f), 11)
                    tot_nodes += int(getattr(engine, "nodes_searched", 0) or 0)
                dt = max(1e-9, time.perf_counter() - t0)
                try:
                    (engine.use_book, engine.use_tb, engine.smp_workers) = sv
                except Exception:
                    pass
                conn.send(("ok", {"nps": tot_nodes / dt, "nodes": tot_nodes}))
            except Exception:
                try:
                    conn.send(("error", traceback.format_exc()))
                except (BrokenPipeError, OSError, EOFError):
                    break
            continue
        if msg[0] != "move":
            continue

        _, fen, mode, value, max_depth = msg
        try:
            if isinstance(fen, tuple):
                # (start_fen, [ucis]): rebuild the board WITH its move stack so
                # the engine's _path repetition tracking sees the whole game --
                # bare-FEN requests left engines threefold-blind in matches
                # (won positions could shuffle into arbiter draws).
                _start_fen, _ucis = fen
                # A new game: a different start, a move stack that did not
                # grow, or one that grew by an odd count (this engine now
                # plays the other colour; within a game it grows by 2).
                # Outside the timed part, so it costs no clock.
                if (_start_fen != _last_game[0] or len(_ucis) <= _last_game[1]
                        or (len(_ucis) - _last_game[1]) % 2):
                    start_new_game(engine)
                _last_game[0], _last_game[1] = _start_fen, len(_ucis)
                board = board_from_fen(_start_fen)
                for _u in _ucis:
                    board.push(chess.Move.from_uci(_u))
            else:
                board = board_from_fen(fen)
            if board.chess960 and not getattr(engine, "SUPPORTS_CHESS960",
                                              False):
                # A pre-960 engine would not crash -- it would search with
                # standard castling and lose its rights, or hand back an
                # e1g1 the board rejects. Refuse loudly instead.
                raise RuntimeError(f"{engine_path} does not support Chess960 "
                                   "(no SUPPORTS_CHESS960)")
            white_to_move = board.turn == chess.WHITE

            # perf_counter, not time.time(): this elapsed feeds match.py's
            # clock bookkeeping and the NPS line -- the engines themselves
            # time on the monotonic clock (engine.py P-09), so an NTP step
            # mid-search would desync the two.
            t0 = time.perf_counter()
            if mode == "time":
                # FI-88: in clock mode the parent sends the budget it computed
                # (index 0, byte-identical to the pre-FI-88 number) PLUS the
                # raw clocks. An engine that manages its own clock (it has
                # get_best_move_clock: Stockfish, and Pygin after v70) gets
                # the clocks; an older Pygin gets the budget as before.
                if isinstance(value, tuple):
                    budget_ms, wt, bt, wi, bi = value
                    if hasattr(engine, "get_best_move_clock"):
                        move = engine.get_best_move_clock(board, wt, bt, wi, bi)
                    else:
                        move = engine.get_best_move_timed(
                            board, budget_ms / 1000.0, max_depth)
                else:
                    move = engine.get_best_move_timed(
                        board, value / 1000.0, max_depth)
            elif mode == "nodes":
                # --nodes mode: fixed node budget via FB-09. The assert
                # refuses pre-FB-09 builds, which silently IGNORE the attr
                # and would play unlimited (a wrong result, not a crash).
                assert hasattr(engine, "node_limit"), \
                    "engine lacks FB-09 node_limit -- cannot play --nodes"
                engine.node_limit = int(value)
                try:
                    move = engine.get_best_move(board, max_depth)
                finally:
                    engine.node_limit = None
            else:
                move = engine.get_best_move(board, int(value))
            elapsed = time.perf_counter() - t0

            nodes = int(getattr(engine, "nodes_searched", 0) or 0)
            depth = int(getattr(engine, "last_depth", 0) or 0)
            white_score = int(getattr(engine, "last_score", 0) or 0)
            time_ms = int(elapsed * 1000)
            nps = int(nodes / elapsed) if elapsed > 0 else 0

            # The engine reports the score from White's point of view; convert it
            # to the moving side's point of view for a UCI-correct info line.
            stm = white_score if white_to_move else -white_score
            mate = None
            score_cp = stm
            if abs(stm) >= mate_threshold:
                plies = mate_score - abs(stm)
                full_moves = (plies + 1) // 2
                mate = full_moves if stm > 0 else -full_moves
                score_cp = None

            pv = str(getattr(engine, "last_pv", "") or "")
            result = ("ok", {
                "uci": move.uci() if move is not None else None,
                "depth": depth,
                "nodes": nodes,
                "time_ms": time_ms,
                "nps": nps,
                "score_cp": score_cp,
                "mate": mate,
                # SF's native WDL (permille, stm POV like score_cp), None for
                # engines that don't publish one -- match.py's adjudication
                # prefers it to any fitted curve when present.
                "wdl": getattr(engine, "last_wdl", None),
                "pv": pv,
                "info": _format_info(depth, score_cp, mate, nodes, nps, time_ms),
            })
        except Exception:
            result = ("error", traceback.format_exc())
        # Send OUTSIDE the compute try: a real engine error becomes an ("error",
        # ...) row, but a dead pipe (parent ended the match / SPRT early-stop /
        # Ctrl-C) must exit quietly -- NOT get caught above and re-sent, which
        # cascaded into the BrokenPipeError double-traceback spam.
        try:
            conn.send(result)
        except (BrokenPipeError, OSError, EOFError):
            break

    # #13: shut down the engine's lazy SMP pool (if it created one) so its
    # shared-memory segment is unlinked rather than leaked when this worker exits.
    pool = getattr(engine, "_smp_pool", None)
    if pool is not None:
        try:
            pool.close()
        except Exception:
            pass
