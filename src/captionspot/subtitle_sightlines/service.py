from collections import Counter
from dataclasses import replace
import math

from ..model import ContractError, mapping
from .subtitle_sightlines_rules import check, settings


def validate(body):
    return settings(mapping(body.get('operation', {}), 'operation'))


def _signal_evidence(prior):
    return next((note for note in prior.evidence if note.get('type') == 'signal'), None)


def _ticket_grade(prior, trusts):
    if trusts and prior.key in trusts:
        return trusts[prior.key].grade
    note = _signal_evidence(prior)
    return note.get('ticket_grade', 'untrusted') if note else 'untrusted'


def _sightline_weak(verdict, plan):
    details = verdict.details or {}
    if details.get('caption_edge_obstructed'):
        return True
    # 无布局核验或视角乘子低于阈值，均视为视线劣势。
    if details.get('sightline') == 'unverified_layout':
        return True
    return verdict.multiplier < plan.weak_sightline_floor


def assess(snapshot, request, entries, route, trusts=None):
    limits = validate(snapshot.policy)
    accepted, reasons = [], Counter()
    for prior in entries:
        try:
            verdict = check(prior.row, request, limits, route)
        except ContractError:
            reasons['INVALID_OPERATION_FIELDS'] += 1
            continue
        if verdict.denial:
            reasons[verdict.denial] += 1
            continue
        if not math.isfinite(verdict.multiplier) or not 0 <= verdict.multiplier <= 3:
            raise ContractError('INVALID_DOMAIN_WEIGHT')
        grade = _ticket_grade(prior, trusts)
        sightline_weak = _sightline_weak(verdict, limits)
        ticket_weak = grade != 'trusted'
        # 余票和视线同时处于劣势的场次直接移出队列，而不是仅靠地板分压低。
        if ticket_weak and sightline_weak:
            reasons['WEAK_TICKET_AND_SIGHTLINE'] += 1
            continue
        combined = prior.signal * verdict.multiplier
        # 防排序倒挂：回退或置信区间过宽等不可靠余票，不允许靠零偏角反超高置信余票。
        capped = combined
        cap_reason = ''
        if grade == 'weak':
            cap = limits.weak_ticket_cap
            if combined > cap:
                capped, cap_reason = cap, 'WEAK_TICKET_CAPPED'
        elif grade == 'untrusted':
            cap = limits.untrusted_ticket_cap
            if combined > cap:
                capped, cap_reason = cap, 'UNTRUSTED_TICKET_CAPPED'
        details = dict(verdict.details) if verdict.details else {}
        details['ticket_grade'] = grade
        details['sightline_weak'] = sightline_weak
        if cap_reason:
            details['score_cap'] = cap_reason
        operator_note = ({'type': 'operator_check', **details},) if details else ()
        accepted.append(replace(prior, signal=capped,
                                evidence=(*prior.evidence, *operator_note)))
    return accepted, dict(reasons)
