from django import template

register = template.Library()


@register.filter
def yen(value):
    """1150 → ¥1,150"""
    try:
        return f'¥{int(value):,}'
    except (TypeError, ValueError):
        return value
