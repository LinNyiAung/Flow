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


SECTIONS = {"store": section_store}

if __name__ == "__main__":
    names = sys.argv[1:] or list(SECTIONS)
    for n in names:
        SECTIONS[n]()
    print(f"\n{failures} failures" if failures else "\nall passed")
    sys.exit(1 if failures else 0)
