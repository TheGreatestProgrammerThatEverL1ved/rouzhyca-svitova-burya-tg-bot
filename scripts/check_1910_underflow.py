"""Verify the reviewed 1910 underflow inventory against fresh offline definitions.

This checks accounting and authoring, not source interpretation. The row rationale
and both country dossiers remain the evidence for payment/consequence meaning.
No credentials, initialized databases, transports or mirrors are used.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
import csv
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bot.campaign_baseline import build_campaign_baseline
from bot.config import BotConfig
from bot.domain.effects import EffectError, apply_effects
from bot.domain.resources import resource_value, set_resource_total
from bot.domain.structured_conditions import EvaluationContext, evaluate_tree


def walk(value, path=''):
    if isinstance(value, dict):
        if value.get('type') == 'add_resource' and value.get('value', 0) < 0:
            yield path, value
        for key, child in value.items():
            yield from walk(child, f'{path}/{key}' if path else key)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from walk(child, f'{path}/{index}')


def at(value, path):
    for part in path.split('/'):
        value = value[int(part)] if isinstance(value, list) else value[part]
    return value


def main():
    payload = json.loads((ROOT / 'config.json').read_text())
    config = BotConfig(bot_token='offline-underflow', **payload)
    baseline = build_campaign_baseline(config)
    bootstrap = payload['campaign_bootstrap']
    definitions = {d['id']: d for entries in bootstrap['control_decisions'].values() for d in entries}
    definitions.update(bootstrap['trigger_definitions'])
    actual = {(identity, path): effect for identity, d in definitions.items() for path, effect in walk(d)}
    with (ROOT / 'docs/Games/Third-Svitova-Burya-1910/UNDERFLOW_INVENTORY.csv').open() as stream:
        rows = list(csv.DictReader(stream))
    keys = [(r['definition_id'], r['effect_path']) for r in rows]
    assert len(set(keys)) == len(rows) == 299
    assert set(keys) == set(actual), 'Inventory must cover every negative typed operation exactly once'
    payment_checks = consequence_checks = 0
    for row in rows:
        identity, path = row['definition_id'], row['effect_path']
        effect = actual[identity, path]
        assert effect['resource'] == row['resource'] and effect['value'] == int(row['requested_delta'])
        assert str(effect.get('clamp_at_zero', 'absent')).lower() == row['clamp_at_zero']
        assert row['reason'].strip() and row['source_reference'].strip()
        target = effect['target']
        acting = row['acting_country']
        other = next(name for name in baseline['countries'] if name != acting)
        target_name = (acting if target == 'acting' else target.get('fixed', other))
        bindings = {target['binding']: other} if isinstance(target, dict) and 'binding' in target else {}
        context = EvaluationContext(acting, 1, target_bindings=bindings)
        amount = -effect['value']
        kind = row['economic_meaning']
        if kind == 'unresolved':
            assert not row['prerequisite_path'] and row['change_status'] == 'preserved'
            continue
        assert kind in {'payment / commitment', 'forced consequence'}
        if kind == 'payment / commitment':
            assert effect.get('clamp_at_zero') is False
            conditions = at(definitions[identity], row['prerequisite_path'])
            prerequisite = {'compare': {'left': {'resource': {'country': target, 'name': effect['resource']}},
                                       'op': '>=', 'right': {'number': amount}}}
            assert prerequisite in conditions, (identity, path, 'missing exact payment prerequisite')
        for before in (0, max(0, amount - 1), amount, amount + 1):
            state = deepcopy(baseline)
            set_resource_total(state['countries'][target_name], effect['resource'], before)
            frozen = deepcopy(state)
            if kind == 'payment / commitment':
                assert evaluate_tree(prerequisite, state, context) == (before >= amount)
            try:
                outcomes = apply_effects(state, {'effects': [effect]}, context,
                    source_kind='underflow_audit', source_id=f'{identity}:{path}', cause_id='offline', caps={})
            except EffectError:
                assert kind == 'payment / commitment' and before < amount, (identity, path, before)
                assert state == frozen
                payment_checks += 1
            else:
                assert kind == 'forced consequence' or before >= amount, (identity, path, before)
                expected = max(0, before - amount)
                assert resource_value(state['countries'][target_name], effect['resource']) == expected
                assert outcomes[0]['before'] == before and outcomes[0]['after'] == expected
                facts = [f for f in state['event_facts'].values() if f['cause_id'] == 'offline']
                assert len(facts) == 1
                assert facts[0]['payload']['requested_delta'] == -amount
                assert facts[0]['payload']['applied_delta'] == expected - before
                if kind == 'forced consequence':
                    consequence_checks += 1
                else:
                    payment_checks += 1
    print('All 299 inventoried operations match fresh definitions:', dict(Counter(r['economic_meaning'] for r in rows)))
    print(f'Zero/partial/exact/above-price executions: {payment_checks} strict payment checks, '
          f'{consequence_checks} consequence checks; amounts and receipts verified')


if __name__ == '__main__':
    main()
