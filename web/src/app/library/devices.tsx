"use client";

import { useCallback, useEffect, useState } from "react";
import { toDataURL } from "qrcode";

import { describeError, type HttpBackend, type PairedDevice } from "@/lib/data";

const DEVICES_POLL_MS = 3_000;

interface Offer {
  image: string;
  expiresAt: number;
  /** Devices already paired when the code was made: a new one means it was used. */
  known: Set<string>;
}

/** Desktop only: pair a phone or tablet with a QR, and see or unpair paired devices. */
export function Devices({ backend }: { backend: HttpBackend }) {
  const [open, setOpen] = useState(false);

  return (
    <div className="flex flex-col gap-2 text-sm">
      <button type="button" className="self-end underline" onClick={() => setOpen((value) => !value)}>
        {open ? "Close devices" : "Devices"}
      </button>
      {open && <DeviceList backend={backend} />}
    </div>
  );
}

function DeviceList({ backend }: { backend: HttpBackend }) {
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

  return (
    <div className="flex flex-col gap-2 rounded border border-neutral-700 p-3">
      <button type="button" onClick={() => void pair()} className="self-start rounded border border-neutral-600 px-3 py-2">
        {offer ? "New code" : "Pair a device"}
      </button>
      {offer &&
        (left > 0 ? (
          <>
            {/* eslint-disable-next-line @next/next/no-img-element -- a data URL made here. */}
            <img src={offer.image} alt="Pairing QR code" width={256} height={256} />
            <p>
              Scan it with Kura on your phone, on the same Wi-Fi. Expires in {Math.floor(left / 60)}:
              {String(left % 60).padStart(2, "0")}.
            </p>
          </>
        ) : (
          <p>The code expired. Generate a new one.</p>
        ))}
      {error && (
        <p role="alert" className="text-red-400">
          {error}
        </p>
      )}
      {devices.length === 0 ? (
        <p className="text-neutral-400">No paired devices.</p>
      ) : (
        <ul>
          {devices.map((device) => (
            <li key={device.id} className="flex flex-wrap items-center gap-2 py-1">
              <span>{device.name}</span>
              <span className="text-neutral-400">
                Paired {new Date(device.created_at).toLocaleString()} · Last seen{" "}
                {device.last_seen_at ? new Date(device.last_seen_at).toLocaleString() : "never"}
              </span>
              <button type="button" className="ml-auto underline" onClick={() => void unpair(device.id)}>
                Unpair
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
