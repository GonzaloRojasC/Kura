/** Finds the paired PC on the Wi-Fi: it announces itself as `_kura._tcp` with its id in the TXT record. */

import { isIPv4 } from "./pairing";

export const SERVICE_TYPE = "_kura._tcp.";
export const DISCOVERY_TIMEOUT_MS = 3_000;

export type MdnsDiscover = (options: { type: string; timeout: number }) => Promise<{
  services: { hosts: string[]; port: number; txt?: Record<string, string> }[];
}>;

/** Base URLs the PC with `pcId` answers on right now (IPv4 only). */
export async function findPcAddresses(discover: MdnsDiscover, pcId: string): Promise<string[]> {
  const { services } = await discover({ type: SERVICE_TYPE, timeout: DISCOVERY_TIMEOUT_MS });
  return services
    .filter((service) => service.txt?.id === pcId)
    .flatMap((service) => service.hosts.filter(isIPv4).map((host) => `http://${host}:${service.port}`));
}
