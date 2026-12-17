"""Logotipo do campus: só PNG, pequeno, lido do cabeçalho do arquivo, sem biblioteca de imagem."""

import struct

from django.core.exceptions import ValidationError

LOGO_MAX_BYTES = 512 * 1024
LOGO_MAX_WIDTH = 2000
LOGO_MAX_HEIGHT = 1000
PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'
LOGO_HELP = 'Arquivo PNG de até 512 KB e até 2000 × 1000 pixels, de preferência com fundo transparente e traço claro.'


def png_size(data):
    """Largura e altura do PNG pelo bloco IHDR, ou `None` se o arquivo não for um PNG."""
    if len(data) < 24 or not data.startswith(PNG_SIGNATURE) or data[12:16] != b'IHDR':
        return None
    return struct.unpack('>II', data[16:24])


def read_logo(uploaded):
    """Conteúdo do logotipo enviado, recusado se não for PNG ou passar do tamanho e das dimensões.

    SVG e outros formatos ficam fora: o PNG não executa script e é servido com o tipo fixo.
    """
    if uploaded.size > LOGO_MAX_BYTES:
        raise ValidationError('Envie um logotipo de até 512 KB.', code='logo_too_large')
    data = uploaded.read()
    size = png_size(data)
    if size is None:
        raise ValidationError('Envie o logotipo em PNG.', code='logo_not_png')
    width, height = size
    if not (0 < width <= LOGO_MAX_WIDTH and 0 < height <= LOGO_MAX_HEIGHT):
        raise ValidationError('Envie um logotipo de até 2000 × 1000 pixels.', code='logo_too_big')
    return data
