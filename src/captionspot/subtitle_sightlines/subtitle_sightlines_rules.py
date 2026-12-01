from dataclasses import dataclass
from math import atan2, degrees, hypot

from ..model import ContractError, integer, mapping, number, sequence
from .contracts import ItemAssessment


@dataclass(frozen=True)
class Optical:
    maximum_angle: float
    min_width: float
    maximum_distance: float
    lean: float
    edge_penalty: float
    weak_ticket_cap: float
    untrusted_ticket_cap: float
    weak_sightline_floor: float


def settings(option):
    return Optical(number(option.get('maximum_angle', 43), 'maximum view angle', 1, 89),
                   number(option.get('minimum_caption_width', 1.6), 'minimum caption width', .5, 25),
                   number(option.get('maximum_distance', 21), 'maximum distance', 2, 150),
                   number(option.get('seat_eye_height', 1.16), 'eye height', .6, 2.5),
                   number(option.get('divider_edge_penalty', .55), 'divider edge penalty', .05, .95),
                   number(option.get('weak_ticket_cap', .9), 'weak ticket score cap', 0, 3),
                   number(option.get('untrusted_ticket_cap', .6), 'untrusted ticket score cap', 0, 3),
                   number(option.get('weak_sightline_floor', 1.05), 'weak sightline threshold', 0, 3))


def position(raw):
    if not isinstance(raw,list) or len(raw)!=3:
        raise ContractError('INVALID_VENUE_POINT')
    return tuple(number(value,'coordinate',-130,130) for value in raw)


def shadow(seat, screen, divider):
    ys = abs(screen[1]-seat[1])
    if ys < 1e-9:
        return False
    plane = divider.get('y')
    y = number(plane, 'divider row', -130, 130)
    step = (y-seat[1])/(screen[1]-seat[1])
    if not 0 < step < 1:
        return False
    projected_h = seat[2] + step*(screen[2]-seat[2])
    projected_x = seat[0] + step*(screen[0]-seat[0])
    left = number(divider.get('left'), 'divider left', -130, 130)
    right = number(divider.get('right'), 'divider right', left, 130)
    return left <= projected_x <= right and projected_h <= number(divider.get('height'), 'divider height', 0, 30)


def edge_shadow(seat, screen, divider, width):
    """隔板投影压住字幕屏边缘但未挡住屏中心：只挡关键字幕边缘，须改变排位而非移除。"""
    ys = abs(screen[1]-seat[1])
    if ys < 1e-9 or width <= 0:
        return None
    plane = divider.get('y')
    if plane is None:
        return None
    y = number(plane, 'divider row', -130, 130)
    step = (y-seat[1])/(screen[1]-seat[1])
    if not 0 < step < 1:
        return None
    # 隔板高度必须够到该排处望向字幕屏的视线高度，才构成遮挡。
    sight_height = seat[2] + step*(screen[2]-seat[2])
    if sight_height > number(divider.get('height'), 'divider height', 0, 30):
        return None
    left = number(divider.get('left'), 'divider left', -130, 130)
    right = number(divider.get('right'), 'divider right', left, 130)
    # 把隔板的横向区间延伸投影到字幕屏平面，得到屏上被挡的 x 区间。
    blocked_l = seat[0] + (left-seat[0])/step
    blocked_r = seat[0] + (right-seat[0])/step
    screen_l, screen_r = screen[0]-width/2, screen[0]+width/2
    overlap_l, overlap_r = max(blocked_l, screen_l), min(blocked_r, screen_r)
    if overlap_r <= overlap_l:
        return None
    # 屏中心仍在遮挡区间内属于完全遮挡，交由 shadow() 判定移除。
    if blocked_l <= screen[0] <= blocked_r:
        return None
    return {'divider_y': y,
            'blocked_screen_x': [round(blocked_l, 4), round(blocked_r, 4)],
            'screen_edge_covered': round((overlap_r-overlap_l)/width, 4)}


def sightline(layout, plan):
    x, y, z = position(layout.get('seat'))
    chair = (x, y, z+plan.lean)
    screen = position(layout.get('screen'))
    angle = degrees(atan2(abs(screen[0]-x), abs(screen[1]-y)))
    far = hypot(screen[0]-x, screen[1]-y)
    if angle > plan.maximum_angle or far > plan.maximum_distance:
        return None, '', 'CAPTION_VIEW_ANGLE'
    width = number(layout.get('width'), 'screen width', 0, 35)
    for barrier in sequence(layout.get('dividers', []), 'seating dividers', 30):
        divider = mapping(barrier, 'divider')
        if shadow(chair, screen, divider):
            return None, '', 'CAPTION_OBSTRUCTED'
    edge_hit = None
    if width > 0:
        for barrier in sequence(layout.get('dividers', []), 'seating dividers', 30):
            edge_hit = edge_shadow(chair, screen, mapping(barrier, 'divider'), width)
            if edge_hit:
                break
    if width < plan.min_width:
        return None, '', 'CAPTION_SCREEN_TOO_SMALL'
    return (angle, far), edge_hit, ''


def caption_channels(raw, viewer, at):
    channels = sequence(raw,'subtitle offers',40)
    available = []
    for track in channels:
        metadata = mapping(track,'subtitle track')
        language = metadata.get('locale')
        if language not in (viewer,'any'):
            continue
        opens = integer(metadata.get('starts',0),'track activates')
        retired = integer(metadata.get('ends',2**53-1),'track expires')
        if not opens<=at<retired:
            continue
        title = metadata.get('channel')
        if isinstance(title,str) and len(title)<45:
            available.append(title)
    return sorted(set(available))


def projected_reserve(room, visitor):
    handrails = room.get('wheelchair_positions')
    if handrails is None:
        return None
    vacancies = sequence(handrails,'wheelchair slots',36)
    band = visitor.facets.get('access_section')
    output = []
    for value in vacancies:
        raw = mapping(value,'wheelchair slot')
        if band and raw.get('section')!=band:
            continue
        if raw.get('reserved') is True:
            continue
        station = integer(raw.get('row'),'aisle row',1,100)
        output.append(station)
    return sorted(set(output))


def audio_readiness(hall, visitor):
    device = visitor.facets.get('caption_receiver')
    if device is None:
        return True
    units = mapping(hall.get('receivers',{}),'receiving devices')
    count = integer(units.get(device,0),'available caption receivers',0,250)
    return count>0


def check(row, request, rule, cohort):
    plan = row['attributes'].get('layout')
    if request.facets.get('step_free') == 'yes' and row['attributes'].get('step_free') is not True:
        return ItemAssessment.refuse('STEP_FREE_ROUTE_REQUIRED')
    if plan is None:
        return ItemAssessment(.84, {'sightline': 'unverified_layout'})
    hall = mapping(plan, 'hall layout')
    if not audio_readiness(hall, request):
        return ItemAssessment.refuse('CAPTION_RECEIVER_UNAVAILABLE')
    tracks = caption_channels(hall.get('tracks', []), request.facets.get('subtitle_locale'), request.at)
    if request.facets.get('subtitle_locale') and not tracks:
        return ItemAssessment.refuse('CAPTION_LANGUAGE_UNAVAILABLE')
    reserve = projected_reserve(hall, request)
    if request.facets.get('access_section') and not reserve:
        return ItemAssessment.refuse('WHEELCHAIR_SLOT_UNAVAILABLE')
    pair, edge_hit, failure = sightline(hall, rule)
    if failure:
        return ItemAssessment.refuse(failure)
    angle, distance = pair
    multiplier = 1.2-.22*angle/rule.maximum_angle
    details = {'caption_angle': round(angle, 2), 'screen_distance': round(distance, 2),
               'caption_channels': tracks, 'accessible_rows': reserve or []}
    if edge_hit:
        # 隔板只挡住关键字幕边缘：保留候选但实际降权，改变真实排位，不只是换说明。
        multiplier *= rule.edge_penalty
        details['caption_edge_obstructed'] = edge_hit
        details['sightline_penalty'] = 'DIVIDER_CAPTION_EDGE'
    return ItemAssessment(multiplier, details)
