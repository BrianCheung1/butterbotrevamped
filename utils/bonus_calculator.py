"""Buff multipliers, used by steal."""


def apply_buff_multiplier(base_value: float, buffs: dict, buff_key: str) -> float:
    """
    Apply buff multiplier to a value.

    Args:
        base_value: The base value to apply buff to
        buffs: Buffs dict from database
        buff_key: Which buff to check (e.g., "exp", "steal_success", "steal_resistance")

    Returns:
        float: The value after buff multiplier applied

    Example:
        >>> buffs = {"exp": {"multiplier": 1.5}}
        >>> apply_buff_multiplier(100, buffs, "exp")
        150.0
    """
    buff = buffs.get(buff_key)
    if not buff:
        return base_value
    return base_value * buff.get("multiplier", 1.0)
