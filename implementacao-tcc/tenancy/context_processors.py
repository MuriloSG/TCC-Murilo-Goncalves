"""Campus da requisição nos templates."""


def campus(request):
    """`campus` é o campus do host, ou `None` fora de campus."""
    return {'campus': getattr(request, 'tenant', None)}
