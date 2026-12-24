"""Per-call session state, the replayable event log, and the processing lease."""

import json

import redis

from app.config import settings

redis_client = redis.Redis.from_url(settings.redis_url, decode_responses=True)

SESSION_TTL_SEC = 60 * 60 * 6


def session_key(call_id: str) -> str:
    return f"session:{call_id}"


def events_key(call_id: str) -> str:
    return f"session_events:{call_id}"


def lease_key(call_id: str) -> str:
    return f"session_lease:{call_id}"


def set_state(call_id: str, payload: dict, ttl_sec: int = SESSION_TTL_SEC) -> None:
    redis_client.set(session_key(call_id), json.dumps(payload), ex=ttl_sec)


def get_state(call_id: str) -> dict:
    data = redis_client.get(session_key(call_id))
    return json.loads(data) if data else {}


def append_events(call_id: str, events: list[dict], ttl_sec: int = SESSION_TTL_SEC) -> None:
    """Append in one round trip, so word-level events stay cheap."""
    if not events:
        return
    with redis_client.pipeline() as pipe:
        pipe.rpush(events_key(call_id), *(json.dumps(event) for event in events))
        pipe.expire(events_key(call_id), ttl_sec)
        pipe.execute()


def get_events_since(call_id: str, since_seq: int) -> list[dict]:
    """Events after ``since_seq``. An event's seq is its 1-based log position."""
    start = max(since_seq, 0)
    raw = redis_client.lrange(events_key(call_id), start, -1)
    return [{**json.loads(value), "seq": start + offset} for offset, value in enumerate(raw, 1)]


def reset_session(call_id: str) -> None:
    redis_client.delete(events_key(call_id), session_key(call_id))


# --- processing lease -------------------------------------------------------
# One worker owns a call at a time, across processes. The owner renews the
# lease while it works; if the process dies the lease expires and the attempt
# becomes retryable. Compare-and-act runs in Lua so a worker that lost its
# lease can never renew or release the next owner's.

_RENEW = """
if redis.call('get', KEYS[1]) == ARGV[1] then
  return redis.call('expire', KEYS[1], ARGV[2])
end
return 0
"""
_RELEASE = """
if redis.call('get', KEYS[1]) == ARGV[1] then
  return redis.call('del', KEYS[1])
end
return 0
"""


def acquire_lease(call_id: str, token: str) -> bool:
    return bool(
        redis_client.set(lease_key(call_id), token, nx=True, ex=settings.job_lease_ttl_sec)
    )


def renew_lease(call_id: str, token: str) -> bool:
    return bool(redis_client.eval(_RENEW, 1, lease_key(call_id), token, settings.job_lease_ttl_sec))


def release_lease(call_id: str, token: str) -> None:
    redis_client.eval(_RELEASE, 1, lease_key(call_id), token)


def lease_is_held(call_id: str) -> bool:
    return bool(redis_client.exists(lease_key(call_id)))
