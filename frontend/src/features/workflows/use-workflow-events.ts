import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  authApi,
  getAccessToken,
  getWebSocketUrl,
  setAccessToken,
} from "../../api/client";
import {
  parseWorkflowSocketMessage,
  type Workflow,
  type WorkflowEvent,
} from "../../api/workflows";

export type WorkflowConnectionState =
  | "connecting"
  | "connected"
  | "reconnecting"
  | "disconnected";

interface WorkflowEventHandlers {
  onSnapshot: (workflow: Workflow, events: WorkflowEvent[]) => void;
  onEvent: (event: WorkflowEvent) => void;
}

export function useWorkflowEvents(
  runId: string,
  handlers: WorkflowEventHandlers,
  enabled = true,
) {
  const queryClient = useQueryClient();
  const handlersRef = useRef(handlers);
  const [connectionState, setConnectionState] =
    useState<WorkflowConnectionState>("connecting");
  const [connectionError, setConnectionError] = useState<string | null>(null);

  handlersRef.current = handlers;

  useEffect(() => {
    if (!enabled) {
      setConnectionState("disconnected");
      setConnectionError(null);
      return;
    }
    let disposed = false;
    let socket: WebSocket | null = null;
    let reconnectTimer: number | undefined;
    let attempts = 0;

    function scheduleReconnect(delay: number, token?: string) {
      if (disposed) return;
      setConnectionState("reconnecting");
      reconnectTimer = window.setTimeout(() => {
        void connect(token);
      }, delay);
    }

    async function connect(tokenOverride?: string) {
      if (disposed) return;
      setConnectionState(attempts === 0 ? "connecting" : "reconnecting");
      let token = tokenOverride ?? getAccessToken();
      if (!token) {
        try {
          const refreshed = await authApi.refresh();
          if (disposed) return;
          if (refreshed) {
            token = refreshed.access_token;
            setAccessToken(token);
          }
        } catch {
          if (!disposed) {
            setConnectionError("Authentication could not be refreshed.");
            setConnectionState("disconnected");
          }
          return;
        }
      }
      if (!token) {
        setConnectionError("Sign in again to receive workflow updates.");
        setConnectionState("disconnected");
        return;
      }

      const currentSocket = new WebSocket(
        getWebSocketUrl(
          `/workflows/runs/${encodeURIComponent(runId)}/events/ws`,
        ),
      );
      socket = currentSocket;
      currentSocket.onopen = () => {
        currentSocket.send(
          JSON.stringify({ type: "authenticate", access_token: token }),
        );
      };
      currentSocket.onmessage = (message) => {
        let payload: unknown;
        try {
          payload = JSON.parse(String(message.data)) as unknown;
        } catch {
          setConnectionError("The workflow sent an unreadable update.");
          currentSocket.close(1003, "Invalid workflow update");
          return;
        }
        const parsed = parseWorkflowSocketMessage(payload);
        if (!parsed) {
          setConnectionError("The workflow sent an invalid update.");
          currentSocket.close(1003, "Invalid workflow update");
          return;
        }
        setConnectionError(null);
        setConnectionState("connected");
        attempts = 0;
        if (parsed.type === "snapshot") {
          queryClient.setQueryData(
            ["workflows", "run", runId],
            parsed.workflow,
          );
          handlersRef.current.onSnapshot(parsed.workflow, parsed.events);
        } else {
          handlersRef.current.onEvent(parsed.event);
          void queryClient.invalidateQueries({
            queryKey: ["workflows", "run", runId],
          });
        }
      };
      currentSocket.onclose = (event) => {
        if (disposed) return;
        if (event.code === 1000) {
          setConnectionState("disconnected");
          return;
        }
        if (event.code === 4404 || event.code === 1008) {
          setConnectionError(
            "The live workflow subscription is unavailable for this account.",
          );
          setConnectionState("disconnected");
          return;
        }
        if (event.code === 4401) {
          void authApi
            .refresh()
            .then((refreshed) => {
              if (disposed) return;
              if (!refreshed) {
                setConnectionError(
                  "Your session expired. Sign in again to receive updates.",
                );
                setConnectionState("disconnected");
                return;
              }
              setAccessToken(refreshed.access_token);
              attempts += 1;
              scheduleReconnect(0, refreshed.access_token);
            })
            .catch(() => {
              if (disposed) return;
              setConnectionError("Authentication could not be refreshed.");
              setConnectionState("disconnected");
            });
          return;
        }
        attempts += 1;
        scheduleReconnect(Math.min(500 * 2 ** (attempts - 1), 10_000));
      };
    }

    setConnectionError(null);
    void connect();
    return () => {
      disposed = true;
      if (reconnectTimer !== undefined) window.clearTimeout(reconnectTimer);
      socket?.close(1000, "Workflow view closed");
    };
  }, [enabled, queryClient, runId]);

  return { connectionState, connectionError };
}
