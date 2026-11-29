// Ошибки клиента API.
//
// `ServiceError` — ответ API-слоя с телом `{"code", "message"}` (ui/130):
// текст показывается дословно и не переписывается интерфейсом (contracts §6,
// п. 2; NFR-UI-13). `NetworkError` — сеть или неразбираемый ответ: для него у
// интерфейса есть своя фраза состояния экрана `unavailable` (ui/110).

export class ServiceError extends Error {
  readonly code: string | null;
  readonly status: number;

  constructor(message: string, status: number, code: string | null = null) {
    super(message);
    this.name = "ServiceError";
    this.code = code;
    this.status = status;
  }
}

export class NetworkError extends Error {
  constructor(message = "network") {
    super(message);
    this.name = "NetworkError";
  }
}
