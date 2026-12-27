"""Teléfonos en formato internacional (E.164), el que exige WaSender."""
import re

from django.core.exceptions import ValidationError

MENSAJE_INVALIDO = (
    'Escribe un celular colombiano de 10 dígitos (300 123 4567) o, si es de '
    'otro país, el número con + y el código del país.'
)


def normalizar_telefono(valor):
    """'300 111 2233' -> '+573001112233'. Lanza ValidationError si no es válido.

    Un número con + (o 00) se respeta como internacional; sin prefijo se
    asume colombiano.
    """
    texto = (valor or '').strip()
    if not re.fullmatch(r'\+?[\d\s().-]+', texto):
        raise ValidationError(MENSAJE_INVALIDO)
    digitos = re.sub(r'\D', '', texto)
    internacional = texto.startswith('+')
    if not internacional and digitos.startswith('00'):
        internacional, digitos = True, digitos[2:]

    if not internacional:
        if re.fullmatch(r'0?(3\d{9}|60\d{8})', digitos):
            digitos = '57' + digitos[-10:]
        elif not re.fullmatch(r'57\d{10}', digitos) and not re.fullmatch(r'[124-9]\d{10,14}', digitos):
            # Con 11 dígitos o más y sin + puede ser extranjero (1 415…), pero
            # si empieza por 3 lo más probable es un celular mal escrito.
            raise ValidationError(MENSAJE_INVALIDO)

    if digitos.startswith('57'):
        valido = re.fullmatch(r'57(3\d{9}|60\d{8})', digitos)
    else:
        valido = re.fullmatch(r'[1-9]\d{7,14}', digitos)
    if not valido:
        raise ValidationError(MENSAJE_INVALIDO)
    return f'+{digitos}'
