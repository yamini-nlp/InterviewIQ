let pendingRequests = 0;

export function isMediaPromptOpen(): boolean {
  return pendingRequests > 0;
}

export async function requestMedia(constraints: MediaStreamConstraints): Promise<MediaStream> {
  pendingRequests += 1;
  try {
    return await navigator.mediaDevices.getUserMedia(constraints);
  } finally {
    setTimeout(() => {
      pendingRequests -= 1;
    }, 600);
  }
}
