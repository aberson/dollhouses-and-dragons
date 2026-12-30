// Test helper (imported only by *.test.ts): a minimal WebSocket double for the ws clients.
// Adapted from the toybox project (MIT), same author. It implements only what the clients touch
// (send, close and the four handler slots); tests push lifecycle events with the trigger helpers.

export interface FakeSocket {
  url: string;
  onopen: WebSocket["onopen"];
  onmessage: WebSocket["onmessage"];
  onclose: WebSocket["onclose"];
  onerror: WebSocket["onerror"];
  send: (data: string) => void;
  close: () => void;
  triggerOpen(): void;
  triggerMessage(data: unknown): void;
  triggerClose(code?: number): void;
  sent: string[];
  closed: boolean;
}

export function makeFakeSocket(url = "ws://x/ws"): FakeSocket {
  const sent: string[] = [];
  const sock: FakeSocket = {
    url,
    onopen: null,
    onmessage: null,
    onclose: null,
    onerror: null,
    sent,
    closed: false,
    send: (data: string) => {
      sent.push(data);
    },
    close: () => {
      sock.closed = true;
    },
    triggerOpen: () => {
      sock.onopen?.call(sock as unknown as WebSocket, {} as Event);
    },
    triggerMessage: (data: unknown) => {
      const payload = typeof data === "string" ? data : JSON.stringify(data);
      sock.onmessage?.call(sock as unknown as WebSocket, { data: payload } as MessageEvent);
    },
    // 1006 (abnormal closure) unless a test names the server's code.
    triggerClose: (code = 1006) => {
      sock.onclose?.call(sock as unknown as WebSocket, { code } as CloseEvent);
    },
  };
  return sock;
}

export function asWs(s: FakeSocket): WebSocket {
  return s as unknown as WebSocket;
}

// A setTimeout stand-in that runs the reconnect at once and records each delay.
export function immediateTimers(delays: number[] = []): typeof setTimeout {
  return ((fn: () => void, ms?: number) => {
    delays.push(ms ?? 0);
    fn();
    return 0 as unknown as ReturnType<typeof setTimeout>;
  }) as typeof setTimeout;
}

// A setTimeout stand-in that only records (the reconnect never fires).
export function recordingTimers(delays: number[]): typeof setTimeout {
  return ((_fn: () => void, ms?: number) => {
    delays.push(ms ?? 0);
    return 0 as unknown as ReturnType<typeof setTimeout>;
  }) as typeof setTimeout;
}

// Replace the global WebSocket with FakeSocket instances (for component tests that drive the real
// ws clients the pages create). Returns the list the sockets are pushed to, in creation order.
// Undo with vi.unstubAllGlobals().
export function installFakeWebSocket(stub: (name: string, value: unknown) => unknown): FakeSocket[] {
  const sockets: FakeSocket[] = [];
  function FakeWebSocket(url: string): FakeSocket {
    const sock = makeFakeSocket(url);
    sockets.push(sock);
    return sock;
  }
  stub("WebSocket", FakeWebSocket);
  return sockets;
}
