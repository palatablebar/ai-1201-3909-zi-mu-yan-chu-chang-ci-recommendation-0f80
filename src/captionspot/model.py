from dataclasses import dataclass, field
from functools import partial
import hashlib
import json
from math import isfinite
import re


class ContractError(ValueError):
    pass


class Conflict(ContractError):
    pass


class Missing(ContractError):
    pass


def encoded(data):
    return json.JSONEncoder(ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':')).encode(data)


def fingerprint(data):
    digest = hashlib.sha256()
    digest.update(encoded(data).encode('utf-8'))
    return digest.hexdigest()


def reject(field, code):
    raise ContractError(f'{field}: {code}')


def mapping(data, field):
    return data if isinstance(data,dict) else reject(field,'OBJECT_REQUIRED')


def text(data, field, limit=256, *, blank=False):
    if isinstance(data,str) and len(data)<=limit:
        out = data.strip()
        if out or blank:
            return out
    return reject(field,'TEXT_REQUIRED')


TAG = re.compile(r'\w[\w.:-]{0,79}',flags=re.UNICODE)


def identifier(data, field):
    if isinstance(data,str) and TAG.fullmatch(data):
        return data
    return reject(field,'INVALID_IDENTIFIER')


def integer(data, field, minimum=0, maximum=9007199254740991):
    if isinstance(data,bool) or not isinstance(data,int) or not minimum<=data<=maximum:
        return reject(field,'INVALID_INTEGER')
    return data


def number(data, field, minimum=0, maximum=1):
    valid = isinstance(data,(int,float)) and not isinstance(data,bool) and minimum<=data<=maximum
    if not valid or not isfinite(data):
        return reject(field,'INVALID_NUMBER')
    return float(data)


def sequence(data, field, maximum):
    if not isinstance(data,list) or len(data)>maximum:
        return reject(field,'INVALID_LIST')
    return data


def strings(data, field, size=30):
    allowed = list(data) if isinstance(data,tuple) else data
    checked = sequence(allowed,field,size)
    return tuple(dict.fromkeys(text(label,field) for label in checked))


def facets(data, field):
    table = mapping(data,field)
    if len(table)>16:
        reject(field,'TOO_MANY_KEYS')
    return {identifier(label,field):text(item,label) for label,item in table.items()}


def validate(schema, data):
    result = {}
    for name, (default, rule) in schema.items():
        value = data.get(name,default)
        result[name] = rule(value,name)
    return result


REQUEST = {
    'query':('',partial(text,limit=512,blank=True)), 'at':(None,integer),
    'region':('central',identifier), 'actor':('desk',identifier),
    'roles':((),partial(strings,size=16)), 'facets':({},facets),
    'follow_up':('',partial(text,blank=True)), 'limit':(5,partial(integer,minimum=1,maximum=30)),
    'cursor':('',partial(text,limit=600,blank=True)),
}


@dataclass(frozen=True)
class Request:
    query: str
    at: int
    region: str = 'central'
    actor: str = 'desk'
    roles: tuple = ()
    facets: dict = field(default_factory=dict)
    follow_up: str = ''
    limit: int = 5
    request_id: str = ''
    cursor: str = ''

    @classmethod
    def parse(cls, source):
        data = mapping(source,'request')
        chosen = validate(REQUEST,data)
        if 'request_id' in data:
            chosen['request_id'] = identifier(data['request_id'],'request_id')
        return cls(**chosen)


@dataclass(frozen=True)
class Candidate:
    key: str
    row: dict
    relevance: float
    evidence: tuple = ()
    signal: float = 1.
    source: str = 'catalog'

    @property
    def score(self):
        return self.relevance * self.signal


ENTRY = {
    'key':(None,identifier), 'revision':(1,partial(integer,minimum=1)),
    'title':(None,text), 'body':('',partial(text,limit=8000,blank=True)),
    'group':('general',identifier), 'region':('central',identifier),
    'roles':((),partial(strings,size=24)), 'tags':((),strings),
    'starts':(0,integer), 'ends':(9007199254740991,integer),
    'attributes':({},mapping), 'facets':({},facets),
}


def record(content):
    inspected = validate(ENTRY,mapping(content,'catalog object'))
    if inspected['starts'] >= inspected['ends']:
        reject('ends','EMPTY_WINDOW')
    flags = inspected['attributes']
    if len(flags)>40 or len(encoded(flags))>24000:
        reject('record','ATTRIBUTE_LIMIT')
    inspected.update(roles=list(inspected['roles']),tags=list(inspected['tags']))
    return inspected
