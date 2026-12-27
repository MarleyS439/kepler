# Kepler Android Integration

Planejamento da arquitetura para controle remoto bidirecional entre o CachyOS (Desktop) e o Android.

## Arquitetura
1. **Backend (Desktop - CachyOS)**: Módulo FastAPI em Python integrado ao projeto principal do Kepler.
2. **Cliente (Android)**: Aplicativo mobile (ou PWA) conectando via WebSocket na rede local.
3. **Segurança**: Autenticação baseada em token de pareamento local.
