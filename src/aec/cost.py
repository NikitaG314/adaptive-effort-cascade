from aec.models import LevelConfig, Usage


def ensure_prices_verified(level: LevelConfig) -> tuple[float, float, float, float]:
    """Return verified prices per MTok or raise if any price is TODO_VERIFY."""
    fields = (
        level.price_in_per_mtok,
        level.price_out_per_mtok,
        level.price_cache_read_per_mtok,
        level.price_cache_write_per_mtok,
    )
    if any(v == "TODO_VERIFY" for v in fields) or level.price_as_of == "TODO_VERIFY":
        raise ValueError(
            f"Level {level.id} ({level.provider}/{level.model}) has unverified TODO_VERIFY pricing."
        )
    return (
        float(level.price_in_per_mtok),
        float(level.price_out_per_mtok),
        float(level.price_cache_read_per_mtok),
        float(level.price_cache_write_per_mtok),
    )


def compute_cost_usd(
    usage: Usage,
    level: LevelConfig,
    *,
    thinking_billed_separately: bool = False,
) -> float:
    """Compute USD cost from provider-reported usage and level config prices."""
    p_in, p_out, p_cache_read, p_cache_write = ensure_prices_verified(level)
    out_tokens = usage.tokens_out + (usage.tokens_thinking if thinking_billed_separately else 0)
    return (
        usage.tokens_in * p_in
        + usage.cache_read * p_cache_read
        + usage.cache_write * p_cache_write
        + out_tokens * p_out
    ) / 1_000_000.0
