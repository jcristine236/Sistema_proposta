"""Liga os gatilhos de evento ao barramento e fornece a proteção de clientes para o Marketing."""

from automacoes.catalogo import GATILHOS
from nucleo.eventos import escutar, fornecer


def _ligar(gatilho):
    def ouvinte(empresa, **dados):
        from automacoes.motor import ao_evento

        ao_evento(empresa, gatilho.chave, dados)

    ouvinte.__name__ = f"auto_{gatilho.chave}"
    escutar(gatilho.evento, modulo="automacoes")(ouvinte)


for _g in GATILHOS.values():
    if _g.evento:
        _ligar(_g)


@fornecer("automacoes.protecao", modulo="automacoes")
def protecao(empresa):
    from automacoes.models import Ajustes

    a = Ajustes.objects.filter(empresa=empresa).first()
    if a is None:
        return {"proteger": True, "etiquetas": ["cliente"]}
    return {"proteger": a.proteger_clientes, "etiquetas": ["cliente"] + [e.lower() for e in a.etiquetas_cliente or []]}
