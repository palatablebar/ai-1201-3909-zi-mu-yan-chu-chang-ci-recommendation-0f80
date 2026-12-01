from collections import Counter
from dataclasses import replace
import math

from ..model import ContractError
from .contracts import SignalPolicy, WeightSummary
from .versioned_codec import configure, pick_route, weight


def validate(policy):
    return configure(SignalPolicy.parse(policy))


def calibrate(snapshot, request, candidates, observations):
    policy = SignalPolicy.parse(snapshot.policy)
    limits = configure(policy)
    cohort = pick_route(request, observations, limits)
    report = Counter()
    trusts = {}
    adjusted = []
    for candidate in candidates:
        value, origin, trust = weight(candidate.row, request, cohort, policy, limits)
        if not math.isfinite(value) or value < 0:
            raise ContractError('NON_FINITE_WEIGHT')
        report[origin] += 1
        trusts[candidate.key] = trust
        signal_note = {'type': 'signal', 'origin': origin, 'ticket_grade': trust.grade}
        if trust.confidence is not None:
            signal_note['confidence'] = round(float(trust.confidence), 7)
        if trust.reason:
            signal_note['confidence_reason'] = trust.reason
        adjusted.append(replace(candidate, signal=value,
                                evidence=(*candidate.evidence, signal_note)))
    return cohort, adjusted, WeightSummary.result(dict(report), adjusted, trusts), trusts


def distribution(snapshot, request, hits, outcomes):
    cohort, scoring, summary, _ = calibrate(snapshot, request, hits, outcomes)
    return cohort, scoring, summary


def time_window(policy, at):
    limits = SignalPolicy.parse(policy)
    first = max(0, at-limits.history)
    return {'first_observation': first, 'before':at, 'maximum_age':limits.history,
            'seconds_covered': max(0,at-first)}


def epoch_horizon(snapshot, at):
    options = time_window(snapshot.policy, at)
    options['policy_generation'] = snapshot.version
    return options
