// Tab capture used to let the assistant see the patient camera panel.
// Requested once when the crew starts voice (a user gesture), but frames are only sent after the crew agrees by voice.
let stream = null, video = null
export async function ensureTabCapture() {
  if (video) return video
  try {
    stream = await navigator.mediaDevices.getDisplayMedia({ video: { frameRate: 2 }, preferCurrentTab: true, selfBrowserSurface: 'include' })
    video = document.createElement('video'); video.srcObject = stream; video.muted = true; await video.play()
    stream.getVideoTracks()[0].addEventListener('ended', () => { video = null; stream = null })
    return video
  } catch { return null }
}
export function tabCapture() { return video }
