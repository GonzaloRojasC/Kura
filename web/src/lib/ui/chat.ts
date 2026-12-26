import type { ChatAction, ChatMessage } from "@/lib/data";

/** The PC accepts at most 40 messages, and the first must be the person's. */
const MAX_MESSAGES = 40;

export function describeAction(action: ChatAction): string {
  const links = (n: number) => (n === 1 ? "1 enlace" : `${n} enlaces`);
  switch (action.type) {
    case "space_created":
      return action.parent ? `Creó el espacio ${action.space} dentro de ${action.parent}` : `Creó el espacio ${action.space}`;
    case "space_moved":
      return action.to ? `Movió ${action.space} a ${action.to}` : `Movió ${action.space} arriba de todo`;
    case "space_renamed":
      return `Renombró ${action.from} a ${action.space}`;
    case "links_added":
      return `Agregó ${links(action.count)} a ${action.space}`;
    case "links_removed":
      return `Sacó ${links(action.count)} de ${action.space}`;
  }
}

export function historyForRequest(messages: ChatMessage[]): ChatMessage[] {
  const recent = messages.slice(-MAX_MESSAGES);
  const start = recent.findIndex((message) => message.role === "user");
  return start < 0 ? [] : recent.slice(start);
}
