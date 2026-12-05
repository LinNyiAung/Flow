"""Ko Toe Pwar personality e2e (A5): the two editable texts and their storage, in-process.

Sections:
  store -- persona defaults, validation, prompt blocks, save/reset through text_overrides, defaults() untouched,
    a stored row that no longer validates is never served and is listed as invalid.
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


SECTIONS = {"store": section_store, "prompts": section_prompts}

if __name__ == "__main__":
    names = sys.argv[1:] or list(SECTIONS)
    for n in names:
        SECTIONS[n]()
    print(f"\n{failures} failures" if failures else "\nall passed")
    sys.exit(1 if failures else 0)
