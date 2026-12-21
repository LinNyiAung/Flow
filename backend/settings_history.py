"""Change history of Plans, App control and announcements (spec section 6, R15-R19): the pure part.

A saved document is turned into flat {key: value} pairs, two of those are compared into change items
[{key, before, after}], and a change's `before` values are put back into a document for an undo. Keys:
  Plans        "<plan>.limits.<feature>" ({mode, quota, period}), "<plan>.cost_cap_usd", "<plan>.price_monthly_mmk",
               "<plan>.price_yearly_mmk", "<plan>.family_max_members", "<plan>.family_max_placeholders",
               "upgrade_contact.en|my", "owner_contact.<field>"
  App control  "switches.<key>.paused|message_en|message_my", "maintenance.on|message_en|message_my|back_by|testers"
  announcements "announcement:<id>" -> the whole announcement (announcement_value), None = didn't exist / deleted.
The readable summaries (the Activity log details, also each change row's summary; ruling 31) live here too.
No database access.
"""
import copy
from datetime import UTC, datetime
from typing import Any, Dict, List, Mapping, Optional

import app_control
from admin_utils import email_for
from plans.catalog import FEATURES, PLANS
from plans.store import OWNER_KEYS

MAX_SUMMARY = 2000  # settings_changes.summary and admin_action_logs details

PLAN_VALUE_KEYS = ("cost_cap_usd", "price_monthly_mmk", "price_yearly_mmk", "family_max_members",
                   "family_max_placeholders")
SWITCH_FIELDS = ("paused", "message_en", "message_my")
MAINTENANCE_FIELDS = ("on", "message_en", "message_my", "back_by", "testers")
TESTERS_KEY = "maintenance.testers"
ANNOUNCEMENT_PREFIX = "announcement:"
ANNOUNCEMENT_FIELDS = ("id", "text_en", "text_my", "style", "link_url", "link_label_en", "link_label_my", "plans",
                       "starts_at", "ends_at", "created_by")


def _gone(key: str) -> ValueError:
    return ValueError(f"{key} is not a setting that can be changed any more")


# ---- Plans ----

def flatten_plans(snapshot: Mapping) -> Dict[str, Any]:
    """{key: value} of a Plans snapshot in the admin API's shape (plans, upgrade_contact, owner_contact)."""
    out: Dict[str, Any] = {}
    for plan, p in snapshot["plans"].items():
        for feature, lim in p["limits"].items():
            out[f"{plan}.limits.{feature}"] = {"mode": lim["mode"], "quota": lim["quota"], "period": lim["period"]}
        for key in PLAN_VALUE_KEYS:
            out[f"{plan}.{key}"] = p.get(key)
    for lang, text in snapshot["upgrade_contact"].items():
        out[f"upgrade_contact.{lang}"] = text
    for field, value in (snapshot.get("owner_contact") or {}).items():
        out[f"owner_contact.{field}"] = value
    return out


def unflatten_plans(snapshot: Mapping, values: Mapping[str, Any]) -> dict:
    """A copy of the snapshot with `values` ({key: value}) put in; ValueError naming a key that is no longer a Plans
    setting (an unknown plan, feature or field)."""
    out = copy.deepcopy(dict(snapshot))
    for key, value in values.items():
        parts = key.split(".")
        if len(parts) == 2 and parts[0] == "upgrade_contact" and parts[1] in ("en", "my"):
            out["upgrade_contact"][parts[1]] = value
        elif len(parts) == 2 and parts[0] == "owner_contact" and parts[1] in OWNER_KEYS:
            out.setdefault("owner_contact", {})[parts[1]] = value
        elif parts[0] in PLANS and len(parts) == 3 and parts[1] == "limits" and parts[2] in FEATURES:
            out["plans"][parts[0]]["limits"][parts[2]] = copy.deepcopy(value)
        elif parts[0] in PLANS and len(parts) == 2 and parts[1] in PLAN_VALUE_KEYS:
            out["plans"][parts[0]][parts[1]] = value
        else:
            raise _gone(key)
    return out


def _fmt_limit(lim: dict) -> str:
    return f"counted {lim['quota']}/{lim['period']}" if lim["mode"] == "counted" else lim["mode"]


def _fmt_price(mmk: Optional[int]) -> str:
    return f"{mmk} MMK" if mmk is not None else "(none)"


def _clip(text: str) -> str:
    return text if len(text) <= MAX_SUMMARY else text[:MAX_SUMMARY - 3] + "..."


def plans_summary(before: Mapping, after: Mapping) -> str:
    """A short readable list of what differs between two Plans snapshots (the plans_update log details)."""
    out = []
    for plan in PLANS:
        b, a = before["plans"][plan], after["plans"][plan]
        for feature in FEATURES:
            old, new = b["limits"][feature], a["limits"][feature]
            if old != new:
                out.append(f"{plan}.{feature}: {_fmt_limit(old)} -> {_fmt_limit(new)}")
        if b["cost_cap_usd"] != a["cost_cap_usd"]:
            out.append(f"{plan} cost cap: {b['cost_cap_usd']:g} -> {a['cost_cap_usd']:g} USD")
        for label, key in (("monthly", "price_monthly_mmk"), ("yearly", "price_yearly_mmk")):
            if b[key] != a[key]:
                out.append(f"{plan} {label} price: {_fmt_price(b[key])} -> {_fmt_price(a[key])}")
        for label, key in (("members", "family_max_members"), ("placeholders", "family_max_placeholders")):
            if b[key] != a[key]:
                out.append(f"{plan} family {label} limit: {b[key]} -> {a[key]}")
    for lang in ("en", "my"):
        if before["upgrade_contact"][lang] != after["upgrade_contact"][lang]:
            out.append(f"upgrade contact ({lang}) changed")
    for key in OWNER_KEYS:
        old, new = before["owner_contact"][key], after["owner_contact"][key]
        if old != new:
            out.append(f"owner contact {key}: {old or '(none)'} -> {new or '(none)'}")
    return _clip("; ".join(out) if out else "no changes")


# ---- App control ----

def flatten_app_control(doc: Mapping) -> Dict[str, Any]:
    """{key: value} of an App control settings document (switches, maintenance)."""
    out: Dict[str, Any] = {}
    for key, sw in doc["switches"].items():
        for field in SWITCH_FIELDS:
            out[f"switches.{key}.{field}"] = sw.get(field)
    for field in MAINTENANCE_FIELDS:
        value = doc["maintenance"].get(field)
        out[f"maintenance.{field}"] = list(value) if field == "testers" else value
    return out


def unflatten_app_control(doc: Mapping, values: Mapping[str, Any]) -> dict:
    """A copy of the document with `values` put in; ValueError naming a key that is no longer an App control setting."""
    out = copy.deepcopy(dict(doc))
    for key, value in values.items():
        parts = key.split(".")
        if len(parts) == 3 and parts[0] == "switches" and parts[1] in app_control.SWITCHES and parts[2] in SWITCH_FIELDS:
            out["switches"].setdefault(parts[1], {})[parts[2]] = value
        elif len(parts) == 2 and parts[0] == "maintenance" and parts[1] in MAINTENANCE_FIELDS:
            out["maintenance"][parts[1]] = copy.deepcopy(value)
        else:
            raise _gone(key)
    return out


def app_control_summary(before: Mapping, after: Mapping) -> str:
    """What differs between two App control documents (the app_control_update log details)."""
    out = []
    for key in app_control.SWITCHES:
        b, a = before["switches"][key], after["switches"][key]
        if b["paused"] != a["paused"]:
            out.append(f"{'paused' if a['paused'] else 'resumed'}: {key}")
        elif b != a:
            out.append(f"message changed: {key}")
    bm, am = before["maintenance"], after["maintenance"]
    if bm["on"] != am["on"]:
        out.append(f"maintenance: {'on' if am['on'] else 'off'}")
    elif bm != am:
        out.append("maintenance settings changed")
    return _clip("; ".join(out) if out else "no changes")


# ---- announcements ----

def announcement_key(announcement_id: str) -> str:
    return ANNOUNCEMENT_PREFIX + announcement_id


def announcement_id_of(key: str) -> Optional[str]:
    return key[len(ANNOUNCEMENT_PREFIX):] if key.startswith(ANNOUNCEMENT_PREFIX) else None


def _iso(value: Any) -> Any:
    return value.astimezone(UTC).isoformat() if isinstance(value, datetime) else value


def announcement_value(row: Optional[Mapping]) -> Optional[dict]:
    """An announcement as its history keeps it (ruling 33): its fields with times as ISO UTC strings; None for none."""
    if row is None:
        return None
    out = {k: _iso(row.get(k)) for k in ANNOUNCEMENT_FIELDS}
    out["plans"] = list(out["plans"] or [])
    return out


def announcement_summary(row: Mapping) -> str:
    """The announcement_create / announcement_update log details: "<id>: <English text>"."""
    return _clip(f"{row['id']}: {row['text_en']}")


# ---- changes ----

def diff(before: Mapping[str, Any], after: Mapping[str, Any]) -> List[dict]:
    """[{key, before, after}] for every key whose value differs (a key missing on one side is None there), by key."""
    return [{"key": k, "before": before.get(k), "after": after.get(k)}
            for k in sorted(set(before) | set(after)) if before.get(k) != after.get(k)]


def still_holds(items: List[Mapping], current: Mapping[str, Any]) -> List[str]:
    """The keys of a change whose current value is no longer the one it set ([] = every field still holds it)."""
    return [it["key"] for it in items if current.get(it["key"]) != it["after"]]


def mask_items(items: List[Mapping], role: Optional[str]) -> List[dict]:
    """The items as `role` may see them: tester emails (maintenance.testers) through email_for (R19)."""
    out = []
    for it in items:
        it = dict(it)
        if it["key"] == TESTERS_KEY:
            for side in ("before", "after"):
                if isinstance(it[side], list):
                    it[side] = [email_for(role, e) for e in it[side]]
        elif announcement_id_of(it["key"]) is not None:  # an announcement's created_by is an admin's email
            for side in ("before", "after"):
                if isinstance(it.get(side), dict) and it[side].get("created_by"):
                    it[side] = {**it[side], "created_by": email_for(role, it[side]["created_by"])}
        out.append(it)
    return out
