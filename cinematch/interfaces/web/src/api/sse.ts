// Разбор `text/event-stream` — ui/130, contracts §3.
//
// `POST /api/v1/messages` отдаёт поток: `event: progress` (`step`, `text`),
// затем `event: response` (`AgentResponse`) или `event: error` (`code`,
// `message`). Формат кадров — спецификация SSE (W3C): поля `event:` и
// `data:`, кадры разделены пустой строкой, строки, начинающиеся с `:`, —
// комментарии (так `sse-starlette` присылает ping).

export interface SseFrame {
  event: string;
  data: string;
}

/** Разобрать один кадр SSE в пару `event`/`data`. */
function parseFrame(raw: string): SseFrame | null {
  let event = "message";
  const data: string[] = [];
  for (const line of raw.split("\n")) {
    if (!line || line.startsWith(":")) continue;
    const colon = line.indexOf(":");
    if (colon === -1) continue;
    const field = line.slice(0, colon);
    // Пробел после двоеточия по спецификации отбрасывается.
    const value = line.slice(colon + 1).replace(/^ /, "");
    if (field === "event") event = value;
    else if (field === "data") data.push(value);
  }
  if (data.length === 0) return null;
  return { event, data: data.join("\n") };
}

/**
 * Читать кадры потока по мере поступления.
 *
 * `TextDecoder` работает в режиме `stream`, поэтому многобайтная кириллица,
 * разрезанная между чанками, не теряется; границы кадров ищутся в накопленном
 * буфере, а `\r\n` нормализуется после склейки, чтобы `\r` и `\n` из разных
 * чанков тоже сложились в перевод строки.
 */
export async function* readSse(body: ReadableStream<Uint8Array>): AsyncGenerator<SseFrame> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const takeFrames = (): SseFrame[] => {
    buffer = buffer.replace(/\r\n/g, "\n");
    const frames: SseFrame[] = [];
    let boundary = buffer.indexOf("\n\n");
    while (boundary !== -1) {
      const frame = parseFrame(buffer.slice(0, boundary));
      buffer = buffer.slice(boundary + 2);
      if (frame) frames.push(frame);
      boundary = buffer.indexOf("\n\n");
    }
    return frames;
  };

  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      for (const frame of takeFrames()) yield frame;
    }
    buffer += decoder.decode();
    buffer = buffer.replace(/\r\n/g, "\n");
    if (buffer.trim()) {
      const frame = parseFrame(buffer);
      if (frame) yield frame;
    }
  } finally {
    reader.releaseLock();
  }
}
