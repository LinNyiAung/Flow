"""Ko Toe Pwar personality e2e (A5): the two editable texts and their storage, in-process.

Sections:
  store -- persona defaults, validation, prompt blocks, save/reset through text_overrides, defaults() untouched,
    a stored row that no longer validates is never served and is listed as invalid.
  prompts -- every prompt builds with the saved texts.
  api -- HTTP against the stub: roles, save/reset, 409/422/404, the log, Myanmar round-trip, an invalid stored row
    (waits for the stub's 60 s refresh).
The persona rows created here are deleted in `finally`.
"""
import asyncio
import os
import sys

os.environ.setdefault("E2E_FAKE_AI", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402,F401

db = __import__("pgcompat").get_db()
failures = 0


def check(ok, name, detail=""):
    global failures
    if not ok:
        failures += 1
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""), flush=True)


def _backend_async(coro_fn):
    """Run backend async code in-process (its DB engine binds to the loop: one asyncio.run per call, a fresh engine)."""
    async def go():
        from sql import db as sqldb
        try:
            return await coro_fn()
        finally:
            await sqldb.dispose_engine()
    return asyncio.run(go())


def _raises(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return True
    return False


def section_store():
    import persona
    import text_overrides as to

    try:
        to._cache.clear()
        to._invalid.clear()
        check(persona.personality() == persona.DEFAULT_PERSONALITY, "store: personality default with an empty cache")
        check(persona.myanmar_style() == persona.DEFAULT_MYANMAR, "store: myanmar default with an empty cache")
        check(persona.default("personality") == persona.DEFAULT_PERSONALITY
              and persona.default("myanmar") == persona.DEFAULT_MYANMAR, "store: default(which)")
        check(persona.KEYS == {"personality": "persona_personality", "myanmar": "persona_myanmar"}
              and persona.LANG == "en" and persona.MAX_CHARS == 1500, "store: keys, language, limit")
        check(persona.PRIORITY_LINE == "The rules below always come first: if anything above disagrees with them, "
                                       "follow the rules below.", "store: priority line")

        check(persona.validate("  hi  ") == "hi", "store: validate trims")
        check(_raises(persona.validate, ""), "store: validate refuses empty")
        check(_raises(persona.validate, "   "), "store: validate refuses blanks")
        check(_raises(persona.validate, "x" * 1501), "store: validate refuses 1501 characters")
        check(_raises(persona.validate, 5), "store: validate refuses a non-string")
        check(persona.validate("x" * 1500) == "x" * 1500, "store: validate accepts 1500 characters")
        check(persona.validate("Say {name} 100%") == "Say {name} 100%", "store: validate allows braces and %")

        check(persona.personality_block("abc") == "🐘 YOUR PERSONALITY:\nabc", "store: personality block")
        check(persona.myanmar_block("abc") == "🗣️ HOW YOU SPEAK MYANMAR:\nabc", "store: myanmar block")
        check(persona.personality_block() == "🐘 YOUR PERSONALITY:\n" + persona.DEFAULT_PERSONALITY
              and persona.myanmar_block() == "🗣️ HOW YOU SPEAK MYANMAR:\n" + persona.DEFAULT_MYANMAR,
              "store: blocks use the current text by default")

        check("persona_personality" not in to.defaults() and "persona_myanmar" not in to.defaults(),
              "store: defaults() has no persona keys")

        async def save_reset():
            row = await to.save("persona_personality", "en", "Be cheerful.", None, "t@example.com")
            served = persona.personality()
            listed = to.rows()[("persona_personality", "en")]
            done = await to.reset("persona_personality", "en", row["version"], "t@example.com")
            return row, served, listed, done

        row, served, listed, done = _backend_async(save_reset)
        check(served == "Be cheerful.", "store: a saved override is served", served)
        check(listed["replaced_default"] == persona.DEFAULT_PERSONALITY and listed["default_changed"] is False,
              "store: rows() compares against the persona default")
        check(done is True and persona.personality() == persona.DEFAULT_PERSONALITY,
              "store: reset brings the default back")
        check(_raises(to.validate, "persona_myanmar", "my", "text"), "store: persona keys are English only")

        # a stored row that no longer validates is never served and is listed as invalid
        db.sql("DELETE FROM text_overrides WHERE key = %s", "persona_myanmar")
        db.sql("INSERT INTO text_overrides (key, lang, text, replaced_default, version, updated_by) "
               "VALUES (%s, %s, %s, %s, 1, %s)",
               "persona_myanmar", "en", "y" * 1600, persona.DEFAULT_MYANMAR, "t@example.com")
        _backend_async(to.load)
        bad = to.rows().get(("persona_myanmar", "en"), {})
        check(persona.myanmar_style() == persona.DEFAULT_MYANMAR, "store: an invalid stored row is not served")
        check(bool(bad.get("invalid")), "store: an invalid stored row is listed with invalid", str(bad.get("invalid")))
    finally:
        db.sql("DELETE FROM text_overrides WHERE key IN ('persona_personality', 'persona_myanmar')")
        to._cache.clear()
        to._invalid.clear()


def section_prompts():
    import ai_chatbot as ac
    import custom_insights_service as cis
    import insights_service as ins
    import persona
    import text_overrides as to

    to._cache.clear()
    to._invalid.clear()
    today = "Tuesday, November 24, 2026"
    chat = ac.financial_chatbot
    pb, mb, prio = "🐘 YOUR PERSONALITY:\nPX-MARK", "🗣️ HOW YOU SPEAK MYANMAR:\nMY-MARK", persona.PRIORITY_LINE

    personas = {
        "chat": (lambda **k: chat._build_system_prompt(today, **k), "WHO YOU ARE"),
        "chat family": (lambda **k: chat._build_system_prompt(today, family=True, **k), "WHO YOU ARE"),
        "weekly": (lambda **k: ins._build_weekly_system_prompt(k.get("personality")), "SECTIONS"),
        "monthly": (lambda **k: ins._build_monthly_system_prompt(k.get("personality")), "SECTIONS"),
        "custom": (lambda **k: cis.custom_system_prompt(k.get("personality")), "SCOPE:"),
    }
    for name, (build, locked) in personas.items():
        p = build(personality="PX-MARK")
        i, j, k = p.find(pb), p.find(prio), p.find(locked)
        check(0 < i < j < k, f"prompts: {name}: personality block, then the priority line, then the locked rules",
              (i, j, k))
        check(p.startswith("You are Ko Toe Pwar (ကိုတိုးပွား), the friendly money helper of the Toe Pwar app: "),
              f"prompts: {name}: still opens with the identity line")
        d = build()
        check(persona.DEFAULT_PERSONALITY in d and persona.personality_block() in d,
              f"prompts: {name}: the default personality with an empty cache")
        if name.startswith("chat"):
            check(persona.DEFAULT_MYANMAR in d, f"prompts: {name}: the default Myanmar style with an empty cache")
        else:
            check("HOW YOU SPEAK MYANMAR" not in p, f"prompts: {name}: has no Myanmar style block")

    for name, build in (("chat", lambda **k: chat._build_system_prompt(today, **k)),
                        ("chat family", lambda **k: chat._build_system_prompt(today, family=True, **k))):
        p = build(myanmar="MY-MARK")
        check(0 < p.find(mb) < p.find(prio), f"prompts: {name}: Myanmar block before the priority line")
        check(p.find(pb.split("\n")[0]) < p.find(mb.split("\n")[0]) < p.find(prio),
              f"prompts: {name}: personality block, then Myanmar block")

    tp = ins.translation_system_prompt(myanmar="MY-MARK")
    check(0 < tp.find(mb) < tp.find(prio) < tp.find("CRITICAL RULES"),
          "prompts: translation: Myanmar block, priority line, then the critical rules")
    check("YOUR PERSONALITY" not in tp, "prompts: translation: has no personality block")
    check(persona.DEFAULT_MYANMAR in ins.translation_system_prompt(),
          "prompts: translation: the default Myanmar style with an empty cache")
    check("Copy every number" in tp and "Output ONLY the translation" in tp
          and "4. Keep emojis exactly as they are" in tp and "6. Output ONLY" in tp
          and "For financial terms:" not in tp and tp.endswith("Translate naturally."),
          "prompts: translation: figure and output rules kept, rule 4 and the term list moved out")

    c = chat._build_system_prompt(today)
    check(all("runs on outside AI providers, and that you don't share which ones" in p and "use its name as written" in p
              for p in (c, chat._build_system_prompt(today, family=True))),
          "chat: asked what runs him, he says outside AI providers and names none; the user's own entries keep their names")
    check("If asked, you can say you are an AI assistant" in c and "say so honestly" in c,
          "prompts: chat keeps the locked AI and honesty lines")
    check(c.count("friendly young elephant") == 1 and persona.DEFAULT_PERSONALITY in c,
          "prompts: chat: 'friendly young elephant' only inside the personality block")
    for gone in ("Use natural, conversational Myanmar that feels native and friendly\n- For financial",
                 "Celebrate staying within budget limits", "Celebrate progress and provide encouragement",
                 "Be warm and encouraging in Myanmar - ", "Use respectful Myanmar expressions naturally \n"):
        check(gone not in c, f"prompts: chat: moved line gone from the locked part: {gone[:40]!r}")

    # Review Focus 1: braces, %, backslashes and a leading # must build and appear verbatim
    odd = 'Say {name} 100% \\n# Hi'
    for name, (build, _) in personas.items():
        try:
            p = build(personality=odd)
            check(odd in p, f"prompts: {name}: a personality with braces, % and # appears verbatim")
        except Exception as e:  # noqa: BLE001
            check(False, f"prompts: {name}: a personality with braces, % and # builds", repr(e))
    for name, build in (("chat", lambda **k: chat._build_system_prompt(today, **k)),
                        ("translation", lambda **k: ins.translation_system_prompt(k.get("myanmar")))):
        try:
            check(odd in build(myanmar=odd), f"prompts: {name}: a Myanmar style with braces, % and # appears verbatim")
        except Exception as e:  # noqa: BLE001
            check(False, f"prompts: {name}: a Myanmar style with braces, % and # builds", repr(e))

    # a saved text is the one served when no argument is given
    to._cache[("persona_personality", "en")] = {"text": "SAVED-P"}
    check("SAVED-P" in chat._build_system_prompt(today) and "SAVED-P" in cis.custom_system_prompt()
          and "SAVED-P" in ins._build_weekly_system_prompt(), "prompts: None means the current saved text")
    to._cache.clear()


BASE = "http://127.0.0.1:8765"


def section_api():
    import time
    import httpx
    import persona
    from test_texts import _admin
    c = httpx.Client(base_url=BASE, timeout=60)
    made = []
    ah = None
    P = "/api/admin/persona"
    try:
        mh, mid = _admin(c, "moderator")
        ah, aid = _admin(c, "admin")
        made += [mid, aid]

        r = c.get(P, headers=mh)
        b = r.json() if r.status_code == 200 else {}
        t = b.get("texts", {})
        check(r.status_code == 200 and b.get("max") == 1500 and set(t) == {"personality", "myanmar"}
              and t["personality"]["default"] == persona.DEFAULT_PERSONALITY
              and t["myanmar"]["default"] == persona.DEFAULT_MYANMAR
              and t["personality"]["override"] is None and t["myanmar"]["override"] is None,
              "api: a moderator sees both defaults, no overrides, max 1500", f"{r.status_code} {r.text[:200]}")
        check(c.get(P).status_code in (401, 403), "api: no token is refused")
        r = c.put(f"{P}/personality", headers=mh, json={"text": "Nope", "version": None})
        check(r.status_code == 403, "api: a moderator cannot save", r.status_code)
        r = c.delete(f"{P}/personality?version=1", headers=mh)
        check(r.status_code == 403, "api: a moderator cannot reset", r.status_code)

        new = "Be cheerful and brief."
        r = c.put(f"{P}/personality", headers=ah, json={"text": f"  {new}  ", "version": None})
        row = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200 and row.get("text") == new and row.get("version") == 1
              and row.get("default_changed") is False and row.get("updated_by"),
              "api: an admin saves a text", f"{r.status_code} {r.text[:200]}")
        o = c.get(P, headers=mh).json()["texts"]["personality"]["override"] or {}
        check(o.get("text") == new and o.get("version") == 1, "api: GET shows the override", o)
        logs = db.sql("SELECT action, details FROM admin_action_logs WHERE admin_id = %s", aid)
        upd = [x for x in logs if x["action"] == "persona_update"]
        check(len(upd) == 1 and "personality" in upd[0]["details"] and new in upd[0]["details"]
              and len(upd[0]["details"]) <= 2000, "api: the log has persona_update", upd)

        r = c.put(f"{P}/personality", headers=ah, json={"text": "Again", "version": None})
        check(r.status_code == 409 and r.json() == {"detail": {
            "code": "text_conflict", "message": "This text was changed by someone else. Reload to see it."}},
              "api: a stale save is 409 text_conflict", f"{r.status_code} {r.text[:200]}")
        o = c.get(P, headers=mh).json()["texts"]["personality"]["override"] or {}
        check(o.get("text") == new, "api: the stale save changed nothing", o)
        r = c.put(f"{P}/personality", headers=ah, json={"text": "Again", "version": 1, "extra": 1})
        check(r.status_code == 422, "api: an unknown body field is refused", r.status_code)

        r = c.put(f"{P}/personality", headers=ah, json={"text": "   ", "version": 1})
        check(r.status_code == 422 and "The text cannot be empty" in str(r.json().get("detail")),
              "api: blanks are 422 'The text cannot be empty'", f"{r.status_code} {r.text[:150]}")
        r = c.put(f"{P}/personality", headers=ah, json={"text": "x" * 1501, "version": 1})
        check(r.status_code == 422 and isinstance(r.json().get("detail"), str), "api: 1501 characters is 422",
              f"{r.status_code} {r.text[:150]}")
        r = c.put(f"{P}/personality", headers=ah, json={"text": "x" * 1500, "version": 1})
        check(r.status_code == 200 and r.json().get("version") == 2, "api: 1500 characters is accepted",
              f"{r.status_code} {r.text[:150]}")

        r = c.put(f"{P}/personality", headers=ah, json={"text": persona.DEFAULT_PERSONALITY, "version": 2})
        check(r.status_code == 200 and r.json() is None
              and c.get(P, headers=mh).json()["texts"]["personality"]["override"] is None
              and not db.sql("SELECT 1 FROM text_overrides WHERE key = 'persona_personality'"),
              "api: saving the default with the version resets it (200, null)", f"{r.status_code} {r.text[:100]}")
        logs = db.sql("SELECT action FROM admin_action_logs WHERE admin_id = %s", aid)
        check(any(x["action"] == "persona_reset" for x in logs), "api: that reset is logged persona_reset")
        r = c.put(f"{P}/personality", headers=ah, json={"text": persona.DEFAULT_PERSONALITY, "version": None})
        check(r.status_code == 200 and r.json() is None, "api: the default with no override stores nothing")

        r = c.put(f"{P}/personality", headers=ah, json={"text": new, "version": None})
        ver = r.json().get("version") if r.status_code == 200 else 0
        r = c.put(f"{P}/personality", headers=ah, json={"text": persona.DEFAULT_PERSONALITY, "version": None})
        check(r.status_code == 409, "api: the default with a stale 'no override' version is 409", r.status_code)
        r = c.delete(f"{P}/personality?version={ver + 5}", headers=ah)
        check(r.status_code == 409, "api: a reset at a stale version is 409", r.status_code)
        r = c.delete(f"{P}/personality?version={ver}", headers=ah)
        check(r.status_code == 200 and r.json() == {"reset": True}, "api: a reset is 200", f"{r.status_code} {r.text[:100]}")
        r = c.delete(f"{P}/personality?version={ver}", headers=ah)
        check(r.status_code == 404, "api: resetting again is 404", r.status_code)
        logs = db.sql("SELECT action FROM admin_action_logs WHERE admin_id = %s", aid)
        check(sum(x["action"] == "persona_reset" for x in logs) == 2, "api: the DELETE is logged persona_reset")

        r = c.put(f"{P}/tone", headers=ah, json={"text": "x", "version": None})
        check(r.status_code == 404, "api: an unknown text is 404", r.status_code)
        r = c.delete(f"{P}/tone?version=1", headers=ah)
        check(r.status_code == 404, "api: resetting an unknown text is 404", r.status_code)
        r = c.put("/api/admin/texts/persona_personality/en", headers=ah, json={"text": "x", "version": None})
        check(r.status_code == 404, "api: the Texts tab API refuses a persona key", r.status_code)
        r = c.get("/api/admin/texts", headers=mh)
        check(r.status_code == 200 and not any(x["key"].startswith("persona_") for x in r.json()["texts"]),
              "api: the Texts tab lists no persona key")

        # Review Focus 4: Myanmar round-trips identically
        my = "ကိုတိုးပွား က ယဉ်ကျေးစွာ ပြောပါ။"
        r = c.put(f"{P}/myanmar", headers=ah, json={"text": my, "version": None})
        check(r.status_code == 200 and r.json().get("text") == my, "api: a Myanmar text is saved",
              f"{r.status_code} {r.text[:100]}")
        g = c.get(P, headers=mh).json()["texts"]["myanmar"]["override"] or {}
        check(g.get("text") == my, "api: GET returns the Myanmar text identical", g)
        c.delete(f"{P}/myanmar?version={g.get('version', 1)}", headers=ah)

        # Review Focus 2: a stored row that no longer validates is shown with `invalid` (after the stub's 60 s reload)
        db.sql("INSERT INTO text_overrides (key, lang, text, replaced_default, version, updated_by) "
               "VALUES (%s, %s, %s, %s, 1, %s)", "persona_personality", "en", "y" * 1600,
               persona.DEFAULT_PERSONALITY, "t@example.com")
        o = None
        for _ in range(25):
            o = c.get(P, headers=mh).json()["texts"]["personality"]["override"]
            if o:
                break
            time.sleep(3)
        check(bool(o) and bool(o.get("invalid")) and o.get("version") == 1,
              "api: a stored row that no longer validates is listed with invalid", o and str(o)[:150])
        r = c.delete(f"{P}/personality?version={(o or {}).get('version', 1)}", headers=ah)
        check(r.status_code == 200, "api: the invalid row is reset at its version", f"{r.status_code} {r.text[:100]}")
        check(c.get(P, headers=mh).json()["texts"]["personality"]["override"] is None,
              "api: nothing is left after that reset")
    finally:
        if ah is not None:
            for which in ("personality", "myanmar"):
                try:
                    for ver in range(1, 5):
                        if c.delete(f"{P}/{which}?version={ver}", headers=ah).status_code != 409:
                            break
                except Exception:  # noqa: BLE001
                    pass
        db.sql("DELETE FROM text_overrides WHERE key IN ('persona_personality', 'persona_myanmar')")
        if made:
            db.sql("DELETE FROM admin_action_logs WHERE admin_id = ANY(%s)", made)
            db.sql("DELETE FROM admins WHERE id = ANY(%s)", made)


def section_try():
    import types
    import httpx
    import persona
    import persona_try
    import stubenv
    from ai_providers.types import Completion
    from test_texts import _admin

    # the sample book is made-up text: no real person in it
    ctx, wk = persona_try.SAMPLE_CHAT_CONTEXT, persona_try.SAMPLE_WEEKLY_CONTEXT
    check("Ks845,000" in ctx and "New phone" in ctx and "Ks262,500" in ctx and "Ks1,200,000" in ctx,
          "try: the sample chat book has the made-up figures")
    check("Ks845,000" in wk and "New phone" in wk and "Food" in wk, "try: the sample week has the made-up figures")
    # the sample chat book adds up: all-time income minus expenses is the total balance
    import re
    kv = {m[0]: int(m[1].replace(",", "")) for m in re.findall(
        r"(Total Balance|Income \(all time\)|Expenses \(all time\)): Ks([\d,]+)\.00", ctx)}
    check(len(kv) == 3 and kv["Income (all time)"] - kv["Expenses (all time)"] == kv["Total Balance"],
          "try: the sample chat book's income minus expenses equals its total balance", kv)

    # the report try is bounded: a too-slow report answers 502 ai_unavailable (forced in-process with a short bound)
    import persona_admin_routes as par
    from fastapi import HTTPException

    async def slow_report(personality, myanmar):
        await asyncio.sleep(5)
        return {}

    real_report, real_bound = par.persona_try.try_report, par.REPORT_TRY_TIMEOUT
    par.persona_try.try_report, par.REPORT_TRY_TIMEOUT = slow_report, 0.05
    par._tries.pop("timeout-admin", None)
    got = None
    try:
        body_t = par.TryBody(kind="report", personality="P", myanmar="M")
        try:
            _backend_async(lambda: par.try_persona(body_t, {"_id": "timeout-admin"}))
        except HTTPException as e:
            got = e
    finally:
        par.persona_try.try_report, par.REPORT_TRY_TIMEOUT = real_report, real_bound
        par._tries.pop("timeout-admin", None)
    check(got is not None and got.status_code == 502 and got.detail["code"] == "ai_unavailable",
          "try: a report try over the time bound is 502 ai_unavailable",
          None if got is None else (got.status_code, got.detail))

    emails = [r["email"] for r in db.sql("SELECT email FROM users LIMIT 50")] if db.sql(
        "SELECT 1 FROM information_schema.tables WHERE table_name = 'users'") else []
    names = [r["name"] for r in db.sql("SELECT name FROM users WHERE name IS NOT NULL LIMIT 50")] if emails else []
    # (single-word names such as "budget" are ordinary words, so only full names with a space are compared)
    check(not any(e and e in ctx + wk for e in emails) and not any(n and " " in n.strip() and n in ctx + wk for n in names),
          "try: no test user's email or name is in the sample book")

    # try_chat passes the drafts and the sample book to the runner, with no owner
    seen = {}

    class FakeClient:
        async def complete(self, model, prompt, **kw):
            seen["prompt"] = prompt
            return Completion("fake answer", 1, 1, "stop")

    async def fake_run(feature, **kw):
        seen["feature"], seen["kw"] = feature, kw
        c = await kw["call"](FakeClient(), types.SimpleNamespace(provider="openai", model="m"))
        return types.SimpleNamespace(value=kw.get("parse", lambda x: x)(c), completion=c)

    real = persona_try._runner.run
    persona_try._runner.run = fake_run
    try:
        out = _backend_async(lambda: persona_try.try_chat("How am I doing?", "PX", "MY"))
    finally:
        persona_try._runner.run = real
    p = seen.get("prompt")
    check(out == "fake answer" and seen.get("feature") == "chat", "try: try_chat returns the answer text", out)
    check(p is not None and "🐘 YOUR PERSONALITY:\nPX" in p.system and "🗣️ HOW YOU SPEAK MYANMAR:\nMY" in p.system
          and "How am I doing?" in p.user and "Ks845,000" in p.user,
          "try: try_chat sends the drafts in the system prompt and the sample book + question as the user part")
    check(seen["kw"].get("user_id") is None and seen["kw"].get("unowned") is True,
          "try: try_chat runs with user_id=None, unowned=True", seen["kw"])

    c = httpx.Client(base_url=BASE, timeout=120)
    made = []
    T = "/api/admin/persona/try"
    try:
        mh, mid = _admin(c, "moderator")
        ah, aid = _admin(c, "admin")
        made += [mid, aid]
        body = {"kind": "chat", "question": "How am I doing?", "personality": "Be cheerful.", "myanmar": "Be polite."}

        r = c.post(T, headers=mh, json=body)
        check(r.status_code == 403, "try: a moderator cannot try", r.status_code)
        check(c.post(T, json=body).status_code in (401, 403), "try: no token is refused")

        before = db.sql("SELECT count(*) AS n FROM ai_usage WHERE user_id IS NULL AND book_id IS NULL")[0]["n"]
        r = c.post(T, headers=ah, json=body)
        a = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200 and isinstance(a.get("answer"), str) and a["answer"].strip(),
              "try: an admin's chat try answers", f"{r.status_code} {r.text[:200]}")
        import time
        time.sleep(1)
        after = db.sql("SELECT count(*) AS n FROM ai_usage WHERE user_id IS NULL AND book_id IS NULL")[0]["n"]
        check(after == before + 1, "try: the chat try is recorded with no user and no book", (before, after))
        check(not db.sql("SELECT 1 FROM text_overrides WHERE key IN ('persona_personality', 'persona_myanmar')")
              and c.get("/api/admin/persona", headers=mh).json()["texts"]["personality"]["override"] is None,
              "try: nothing is stored")

        r = c.post(T, headers=ah, json={"kind": "report", "question": None,
                                        "personality": "Be cheerful.", "myanmar": "Be polite."})
        a = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200 and str(a.get("english", "")).strip() and str(a.get("myanmar", "")).strip(),
              "try: a report try gives english and myanmar", f"{r.status_code} {r.text[:200]}")

        for name, bad in (("no question", {**body, "question": None}), ("blank question", {**body, "question": "   "}),
                          ("501-char question", {**body, "question": "q" * 501}),
                          ("empty personality", {**body, "personality": "  "}),
                          ("long myanmar", {**body, "myanmar": "m" * 1501}),
                          ("unknown kind", {**body, "kind": "other"}), ("extra field", {**body, "x": 1})):
            r = c.post(T, headers=ah, json=bad)
            check(r.status_code == 422, f"try: {name} is 422", f"{r.status_code} {r.text[:120]}")
            if name == "empty personality":
                check(str(r.json().get("detail", "")).startswith("Personality: "),
                      "try: the empty-text error names the Personality box", r.text[:120])
            if name == "long myanmar":
                check(str(r.json().get("detail", "")).startswith("How he speaks Myanmar: "),
                      "try: the too-long error names the Myanmar box", r.text[:120])
        r = c.post(T, headers=ah, json={**body, "question": "  hi  "})
        check(r.status_code == 200, "try: a padded question is trimmed and accepted", r.status_code)

        # Review Focus 5: every provider fails -> 502 ai_unavailable, nothing saved
        stubenv.set_fake_ai(openai="billing", gemini="billing", claude="billing")
        try:
            r = c.post(T, headers=ah, json=body)
            check(r.status_code == 502 and r.json() == {"detail": {
                "code": "ai_unavailable",
                "message": "Ko Toe Pwar couldn't answer just now. Try again in a moment."}},
                  "try: every provider failing is 502 ai_unavailable", f"{r.status_code} {r.text[:200]}")
            r = c.post(T, headers=ah, json={**body, "kind": "report"})
            check(r.status_code == 502 and r.json()["detail"]["code"] == "ai_unavailable",
                  "try: a failing report try is 502 ai_unavailable", f"{r.status_code} {r.text[:200]}")
        finally:
            stubenv.clear_fake_ai()
        check(not db.sql("SELECT 1 FROM text_overrides WHERE key IN ('persona_personality', 'persona_myanmar')"),
              "try: nothing saved after a failure")

        # the 31st accepted try in an hour is refused (fresh admin: a clean limiter)
        lh, lid = _admin(c, "admin")
        made.append(lid)
        codes = [c.post(T, headers=lh, json=body).status_code for _ in range(31)]
        r = c.post(T, headers=lh, json=body)
        check(codes[:30] == [200] * 30 and codes[30] == 429, "try: the 31st try within the hour is 429", codes)
        check(r.status_code == 429 and r.json() == {"detail": {
            "code": "try_limit", "message": "That's 30 tries in the last hour. Try again later."}},
              "try: the limit answer", f"{r.status_code} {r.text[:200]}")
        r = c.post(T, headers=lh, json={**body, "question": ""})
        check(r.status_code == 422, "try: a validation failure is 422 even over the limit", r.status_code)
    finally:
        stubenv.clear_fake_ai()
        if made:
            db.sql("DELETE FROM admin_action_logs WHERE admin_id = ANY(%s)", made)
            db.sql("DELETE FROM admins WHERE id = ANY(%s)", made)


SECTIONS = {"store": section_store, "prompts": section_prompts, "api": section_api, "try": section_try}

if __name__ == "__main__":
    names = sys.argv[1:] or list(SECTIONS)
    for n in names:
        SECTIONS[n]()
    print(f"\n{failures} failures" if failures else "\nall passed")
    sys.exit(1 if failures else 0)
