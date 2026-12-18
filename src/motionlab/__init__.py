"""MotionLab — app desktop de video explicativo com motion editorial.

Contratos, diretor (regras/local/nuvem), biblioteca de ilustracao procedural
e motor de sincronia. Todo o desenho visual e gerado por codigo; nenhuma IA
escreve codigo executavel.
"""

from .identity import PRODUCT_ID, PRODUCT_NAME, PRODUCT_VERSION

__product__ = PRODUCT_NAME
__product_id__ = PRODUCT_ID
__version__ = PRODUCT_VERSION

__all__ = ["__product__", "__product_id__", "__version__"]
