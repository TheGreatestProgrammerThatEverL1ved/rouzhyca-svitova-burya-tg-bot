"""Localized private modifier explanations shared by player and Admin views."""
from html import escape

from .campaign_localization import campaign_text
from .domain.modifier_breakdown import assess_modifier_breakdown
from .presentation import modifier_label


def _number(value):
    text = str(value)
    return text[:-2] if text.endswith('.0') else text


def describe_modifier_breakdown(snapshot, country, translate, *, include_neutral=False):
    def tr(key, **kwargs):
        return escape(translate('modifier_breakdown', key, **kwargs))

    sections = []
    for item in assess_modifier_breakdown(snapshot, country):
        if not include_neutral and item.base == 1 and not item.contributors and item.happiness == 1:
            continue
        lines = [f'<b>{escape(modifier_label(item.key, translate))}</b>',
                 tr(item.base_source, value=_number(item.base) if item.base is not None else '—')]
        factors = [_number(item.base)] if item.base is not None else []
        production_factors = list(factors)
        for contributor in item.contributors:
            source = tr(contributor.source)
            name = escape(campaign_text(contributor.name, translate)) if contributor.name else ''
            label = f'{source}: {name}' if name else source
            factor = ' ×' + escape(_number(contributor.multiplier)) if contributor.multiplier is not None else ''
            lines.append(f'• {label}{factor} — {tr(contributor.status)}')
            if contributor.status in {'active', 'core_duplicate'}:
                factors.append(_number(contributor.multiplier))
                if contributor.status == 'active':
                    production_factors.append(_number(contributor.multiplier))
        if item.effective is None:
            lines.append(tr('unavailable'))
        else:
            lines.append(tr('product', factors=' × '.join(factors), value=_number(item.effective)))
        if item.key == 'factory_production' and item.production is not None:
            lines.append(tr('production', factors=' × '.join(production_factors),
                            value=_number(item.production), happiness=item.happiness,
                            total=_number(item.production * item.happiness)))
            if item.happiness == 2 or any(c.status == 'core_duplicate' for c in item.contributors):
                lines.append(tr('happiness_note'))
        sections.append('\n'.join(lines))
    if not sections:
        return ''
    return f"<b>{tr('heading')}</b>\n{tr('note')}\n\n" + '\n\n'.join(sections)
