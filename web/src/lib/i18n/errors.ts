/**
 * Every error message the owner can read, in Spanish (the only UI language for
 * now). Kept in one module so a second language can be added later.
 */
export const ERRORS = {
  network: "No se puede conectar con Kura en esta PC. ¿Está abierto kura-server?",
  networkFallback: "Error de red",
  invalidUrl: "Eso no parece un enlace válido.",
  notFound: "Ese enlace ya no existe.",
  notFailed: "Solo se pueden reintentar los enlaces que fallaron.",
  unauthorized: "Kura en esta PC rechazó el token del dispositivo.",
  invalidName: "El nombre de un espacio necesita de 1 a 60 caracteres.",
  invalidVault: "Ese archivo no es una bóveda de Kura.",
  agentUnavailable: "No se pudo responder ahora. Intenta de nuevo en un rato.",
  invalidQuestion: "Escribe una pregunta de hasta 500 caracteres.",
  spaceDeleted: "Ese espacio se eliminó.",
  invalidSpace: "Ese espacio no está disponible. Intenta de nuevo.",
  spaceCycle: "Un espacio no puede ir dentro de sí mismo ni de uno de sus subespacios.",
  notConfigured: "Primero configura la dirección de tu PC y el token del dispositivo en Ajustes.",
  needAddressAndToken: "Hacen falta la dirección de la PC y el token del dispositivo.",
  needAddress: "Primero ingresa la dirección de la PC.",
  invalidCode: "Ese código de emparejamiento venció o ya se usó. Genera un QR nuevo en la PC.",
  tooManyAttempts: "Demasiados intentos de emparejamiento. Espera 5 minutos y vuelve a intentar.",
  unverifiedPc: "Esa dirección no pudo demostrar que es tu PC emparejada. Escanea de nuevo el QR de tu PC.",
  pcNotVerified: "No se pudo verificar la PC. Genera un QR nuevo en la PC y vuelve a intentar.",
  pcUnreachable: "No se pudo llegar a la PC. Revisa que los dos estén en la misma red Wi-Fi y vuelve a intentar.",
  notKuraQr: "Este no es un QR de emparejamiento de Kura.",
  otherVersionQr: "Este QR es de otra versión de Kura. Actualiza las dos apps.",
  olderPcQr: "Este QR viene de un Kura más antiguo en la PC. Actualiza la app de escritorio y escanea un QR nuevo.",
  cameraDenied: "Permite el uso de la cámara para escanear el QR de emparejamiento.",
  scannerInstall: "No se pudo instalar el lector de QR. Intenta de nuevo.",
  timedOut: "Se agotó el tiempo de espera",
  server: (status: number | null) => `Kura en esta PC devolvió un error${status ? ` (${status})` : ""}.`,
} as const;
