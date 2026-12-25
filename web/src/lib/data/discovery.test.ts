import { describe, expect, it, vi } from "vitest";

import { findPcAddresses } from "./discovery";

describe("findPcAddresses", () => {
  it("keeps only the IPv4 addresses of the service whose id matches the paired PC", async () => {
    const discover = vi.fn(async () => ({
      services: [
        { hosts: ["192.168.1.9"], port: 8765, txt: { id: "other" } },
        { hosts: ["192.168.1.5", "fe80::1%wlan0"], port: 9000, txt: { id: "pc-abc" } },
        { hosts: ["192.168.1.7"], port: 8765 },
      ],
    }));

    expect(await findPcAddresses(discover, "pc-abc")).toEqual(["http://192.168.1.5:9000"]);
    expect(discover).toHaveBeenCalledWith({ type: "_kura._tcp.", timeout: expect.any(Number) });
  });
});
