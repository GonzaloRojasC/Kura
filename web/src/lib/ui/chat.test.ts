import { describe, expect, it } from "vitest";

import { describeAction, historyForRequest } from "./chat";

describe("describeAction", () => {
  it("says in Spanish what the chat changed", () => {
    expect(describeAction({ type: "space_created", space: "Datos" })).toBe("Creó el espacio Datos");
    expect(describeAction({ type: "space_renamed", space: "Nuevo", from: "Viejo" })).toBe("Renombró Viejo a Nuevo");
    expect(describeAction({ type: "links_added", space: "Leer", count: 1 })).toBe("Agregó 1 enlace a Leer");
    expect(describeAction({ type: "links_added", space: "Leer", count: 3 })).toBe("Agregó 3 enlaces a Leer");
    expect(describeAction({ type: "links_removed", space: "Leer", count: 2 })).toBe("Sacó 2 enlaces de Leer");
    expect(describeAction({ type: "space_created", space: "Postres", parent: "Cocina" })).toBe("Creó el espacio Postres dentro de Cocina");
    expect(describeAction({ type: "space_moved", space: "Postres", to: "Cocina" })).toBe("Movió Postres a Cocina");
    expect(describeAction({ type: "space_moved", space: "Postres", to: null })).toBe("Movió Postres arriba de todo");
  });
});

describe("historyForRequest", () => {
  it("keeps the last 40 messages and starts with the person", () => {
    const many = Array.from({ length: 45 }, (_, n) => ({ role: n % 2 ? ("assistant" as const) : ("user" as const), content: `m${n}` }));

    const sent = historyForRequest(many);

    expect(sent.length).toBeLessThanOrEqual(40);
    expect(sent[0].role).toBe("user");
    expect(sent.at(-1)?.content).toBe("m44");
  });
});
