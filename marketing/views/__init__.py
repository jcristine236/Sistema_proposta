from nucleo.auditoria import auditar


def registrar(request, acao: str, entidade: str, descricao: str = "") -> None:
    """Auditoria das ações do Marketing (quem, empresa, o quê)."""
    auditar(request, usuario=request.usuario, empresa_id=request.empresa.id, acao=acao, entidade=entidade,
            descricao=descricao)
