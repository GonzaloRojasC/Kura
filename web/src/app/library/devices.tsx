"use client";

import { useCallback, useEffect, useState } from "react";
import { toDataURL } from "qrcode";

import { describeError, type HttpBackend, type PairedDevice } from "@/lib/data";
import { ES } from "@/lib/i18n/es";
import { relativeTime } from "@/lib/ui/time";

import { Icon } from "./ui/icons";

const DEVICES_POLL_MS = 3_000;

interface Offer {
  image: string;
  expiresAt: number;
  /** Devices already paired when the code was made: a new one means it was used. */
  known: Set<string>;
}

/** Desktop only: pair a phone or tablet with a QR, and see or unpair paired devices. */
export function DeviceList({ backend }: { backend: HttpBackend }) {
  const [devices, setDevices] = useState<PairedDevice[]>([]);
  const [offer, setOffer] = useState<Offer | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const next = await backend.listDevices();
      setDevices(next);
      setOffer((current) => (current && next.some((device) => !current.known.has(device.id)) ? null : current));
      setError(null);
    } catch (reason) {
      setError(describeError(reason));
    }
  }, [backend]);

  useEffect(() => {
    const first = setTimeout(() => void refresh(), 0);
    const poll = setInterval(() => void refresh(), DEVICES_POLL_MS);
    const clock = setInterval(() => setNow(Date.now()), 1_000);
    return () => {
      clearTimeout(first);
      clearInterval(poll);
      clearInterval(clock);
    };
  }, [refresh]);

  const pair = async () => {
    try {
      const known = new Set((await backend.listDevices()).map((device) => device.id));
      const code = await backend.createPairing();
      const image = await toDataURL(code.qr, { width: 256, margin: 2 });
      setNow(Date.now());
      setOffer({ image, expiresAt: Date.parse(code.expires_at), known });
      setError(null);
    } catch (reason) {
      setError(describeError(reason));
    }
  };

  const unpair = async (id: string) => {
    try {
      await backend.unpair(id);
      await refresh();
    } catch (reason) {
      setError(describeError(reason));
    }
  };

  const left = offer ? Math.max(0, Math.ceil((offer.expiresAt - now) / 1_000)) : 0;
  const clock = new Date(now);

  return (
    <>
      <button type="button" onClick={() => void pair()} className="k-btn primary" style={{ alignSelf: "flex-start" }}>
        <Icon name="plus" className="size-[16px]" />
        {offer ? ES.devices.newCode : ES.devices.pair}
      </button>
      {offer &&
        (left > 0 ? (
          <>
            {/* eslint-disable-next-line @next/next/no-img-element -- a data URL made here. */}
            <img src={offer.image} alt={ES.devices.qrAlt} width={256} height={256} style={{ borderRadius: 16, alignSelf: "center" }} />
            <p className="k-foot">{ES.devices.scanHint(`${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`)}</p>
          </>
        ) : (
          <p className="k-foot">{ES.devices.expired}</p>
        ))}
      {error && (
        <p role="alert" className="k-alert">
          {error}
        </p>
      )}
      {devices.length === 0 ? (
        <p className="k-foot">{ES.devices.none}</p>
      ) : (
        <ul style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {devices.map((device) => (
            <li key={device.id} className="k-glass" style={{ display: "flex", alignItems: "center", gap: 12, padding: "12px 14px", borderRadius: 14 }}>
              <Icon name="devices" />
              <span style={{ minWidth: 0 }}>
                <span style={{ display: "block", fontWeight: 500 }}>{device.name}</span>
                <span className="k-row" style={{ justifyContent: "flex-start" }}>
                  {ES.devices.paired(relativeTime(device.created_at, clock))} ·{" "}
                  {ES.devices.lastSeen(device.last_seen_at ? relativeTime(device.last_seen_at, clock) : null)}
                </span>
              </span>
              <button type="button" className="k-btn ghost small danger" style={{ marginLeft: "auto" }} onClick={() => void unpair(device.id)}>
                {ES.devices.unpair}
              </button>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
