"""Cache das telas públicas, com chave e geração por campus, invalidado após cada escrita; sem Redis, as telas usam o banco."""

import hashlib
import json
import logging
import time
from functools import partial

from django.core.cache import caches
from django.core.cache.backends.dummy import DummyCache
from django.db import connection, transaction
from django.db.models.signals import post_delete, post_save
from redis.exceptions import RedisError

from tenancy.context import platform_scope, require_tenant

logger = logging.getLogger(__name__)

ALIAS = 'public'
PAUSE_SECONDS = 30

OPTIONS = 'options'
CALENDAR_GRID = 'calendar-grid'
ORIGINAL_GRID = 'original-grid'
TTL = {
    OPTIONS: 60 * 60,
    CALENDAR_GRID: 10 * 60,
    ORIGINAL_GRID: 30 * 60,
}

USER_PUBLIC_FIELDS = ('name', 'username', 'is_active')

HIT = 'hit'
MISS = 'miss'
BYPASS = 'bypass'

UNAVAILABLE = (RedisError, OSError)

_paused_until = 0.0


def backend():
    return caches[ALIAS]


def is_enabled():
    """O cache só é usado com um backend real e fora da pausa que segue uma falha."""
    return not isinstance(backend(), DummyCache) and time.monotonic() >= _paused_until


def pause(operation, error):
    """Deixa de chamar o Redis por `PAUSE_SECONDS` neste processo e registra a falha uma vez."""
    global _paused_until
    _paused_until = time.monotonic() + PAUSE_SECONDS
    logger.warning('REDIS UNAVAILABLE %s: %s', operation, type(error).__name__)


def resume():
    """Encerra a pausa; usado pelos testes para não depender do relógio."""
    global _paused_until
    _paused_until = 0.0


def generation_key(tenant_id):
    return f'public:{tenant_id}:generation'


def cache_key(tenant_id, resource, generation, params):
    """Chave de tamanho fixo pelo campus e pelo hash dos parâmetros já normalizados, sem texto da URL."""
    if resource not in TTL:
        raise ValueError(f'Tipo de cache desconhecido: {resource}')
    canonical = json.dumps(params, sort_keys=True, default=str, separators=(',', ':'))
    digest = hashlib.sha256(canonical.encode()).hexdigest()[:32]
    return f'public:{tenant_id}:{resource}:g{generation}:{digest}'


def current_generation(tenant_id):
    """Geração atual do campus; quando o contador não existe, é criado com um valor que nunca repete um anterior."""
    cache = backend()
    key = generation_key(tenant_id)
    generation = cache.get(key)
    if generation is None:
        cache.add(key, time.time_ns(), timeout=None)
        generation = cache.get(key)
    return generation


def bump_generation(tenant_id):
    """Incrementa a geração do campus; é chamado só depois do commit, e uma falha nunca chega a quem escreveu."""
    if isinstance(backend(), DummyCache):
        return
    key = generation_key(tenant_id)
    try:
        try:
            generation = backend().incr(key)
        except ValueError:
            generation = time.time_ns()
            backend().add(key, generation, timeout=None)
    except UNAVAILABLE as error:
        pause('invalidate', error)
        return
    logger.info('CACHE INVALIDATED tenant=%s generation=%s', tenant_id, generation)


def scheduled(tenant_id):
    """Diz se a transação já agendou o incremento da geração do campus."""
    return any(
        isinstance(item[1], partial) and item[1].func is bump_generation and item[1].args == (tenant_id,)
        for item in connection.run_on_commit
    )


def invalidate_on_commit(tenant_id=None):
    """Agenda o incremento da geração do campus, o corrente se nenhum for dado, após o commit.

    Um rollback descarta o agendamento, e cada campus é agendado uma vez por transação.
    """
    if tenant_id is None:
        tenant_id = require_tenant().pk
    if not scheduled(tenant_id):
        transaction.on_commit(partial(bump_generation, tenant_id), robust=True)


class Lookup:
    """Leituras do cache de uma requisição no campus corrente, com a geração lida uma vez e o estado para o cabeçalho."""

    def __init__(self):
        self.tenant_id = require_tenant().pk
        self.statuses = []
        self._generation = None

    @property
    def status(self):
        if not self.statuses or BYPASS in self.statuses:
            return BYPASS
        return HIT if all(status == HIT for status in self.statuses) else MISS

    def generation(self):
        if self._generation is None:
            self._generation = current_generation(self.tenant_id)
        return self._generation

    def fetch(self, resource, params, builder):
        """Valor do recurso pelos parâmetros, do cache quando houver, ou do `builder`, que consulta o banco."""
        if not is_enabled():
            self.statuses.append(BYPASS)
            return builder()
        try:
            key = cache_key(self.tenant_id, resource, self.generation(), params)
            value = backend().get(key)
        except UNAVAILABLE as error:
            pause('read', error)
            self.statuses.append(BYPASS)
            return builder()
        except (ValueError, TypeError):
            value = None
        if value is not None:
            self.statuses.append(HIT)
            logger.debug('CACHE HIT %s', resource)
            return value
        value = builder()
        self.statuses.append(MISS)
        logger.debug('CACHE MISS %s', resource)
        try:
            backend().set(key, value, TTL[resource])
        except UNAVAILABLE as error:
            pause('write', error)
        return value


def changed_public_fields(fields, update_fields):
    """Diz se a gravação toca algum campo público; sem `update_fields`, toda gravação toca."""
    return fields is None or update_fields is None or bool(set(update_fields) & set(fields))


def instance_tenant(instance):
    """Campus do registro de um model de campus."""
    return [instance.tenant_id]


def account_tenants(user):
    """Campi com que a conta tem vínculo, já que ela mesma não pertence a um campus."""
    from accounts.models import Membership

    with platform_scope('Cache público: campi da conta alterada'):
        return list(Membership.all_tenants.filter(user_id=user.pk).values_list('tenant_id', flat=True))


def watch(model, fields=None, tenants=instance_tenant):
    """Invalida os campi de `tenants` após o commit; com `fields`, só quando um deles é gravado, o que poupa o login."""
    def invalidate(instance):
        for tenant_id in tenants(instance):
            invalidate_on_commit(tenant_id)

    def saved(sender, instance, update_fields=None, **kwargs):
        if changed_public_fields(fields, update_fields):
            invalidate(instance)

    def deleted(sender, instance, **kwargs):
        invalidate(instance)

    post_save.connect(saved, sender=model, weak=False, dispatch_uid=f'public_cache_save_{model._meta.label}')
    post_delete.connect(deleted, sender=model, weak=False, dispatch_uid=f'public_cache_delete_{model._meta.label}')

