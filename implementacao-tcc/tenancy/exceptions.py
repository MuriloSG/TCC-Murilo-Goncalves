"""Recusas do isolamento por campus.

As três primeiras são erros de programação: indicam código que acessou dados de campus sem campus
definido ou tentou gravar fora dele. Nunca são convertidas em lista vazia nem em lista completa.
`CrossTenantReference` é uma `ValidationError`, porque pode nascer de um identificador forjado num formulário.
"""

from django.core.exceptions import ValidationError

CROSS_TENANT_REFERENCE_MESSAGE = 'O registro escolhido pertence a outro campus. Escolha um registro deste campus.'


class TenantContextMissing(RuntimeError):
    """Consulta ou gravação de dados de campus sem campus definido."""

    def __init__(self, message='Acesso a dados de campus sem campus definido.'):
        super().__init__(message)


class PlatformScopeRequired(RuntimeError):
    """Acesso sem filtro de campus fora de `platform_scope`."""

    def __init__(self, message='O acesso a todos os campi exige platform_scope com o motivo.'):
        super().__init__(message)


class CrossTenantWrite(RuntimeError):
    """Gravação num campus diferente do campus corrente ou troca do campus de um registro gravado."""

    def __init__(self, message='O registro pertence a outro campus, e o campus de um registro gravado não muda.'):
        super().__init__(message)


class CrossTenantReference(ValidationError):
    """Referência, por chave estrangeira, a um registro de outro campus."""

    def __init__(self, field_name):
        super().__init__({
            field_name: ValidationError(CROSS_TENANT_REFERENCE_MESSAGE, code='cross_tenant_reference'),
        })
