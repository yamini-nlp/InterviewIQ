import type { VisemeTrack } from "./visemes";

export type AvatarMood = "idle" | "speaking" | "thinking" | "listening";

export interface AvatarPose {
  open: number;
  round: number;
  blink: number;
  brow: number;
  smile: number;
  gazeX: number;
  gazeY: number;
  headX: number;
  headY: number;
  tilt: number;
  breath: number;
}

const ease = (from: number, to: number, dt: number, speed: number) =>
  from + (to - from) * (1 - Math.exp(-speed * dt));

export function createMotion(track: VisemeTrack, reducedMotion: boolean) {
  const pose: AvatarPose = {
    open: 0,
    round: 0,
    blink: 0,
    brow: 0,
    smile: 0,
    gazeX: 0,
    gazeY: 0,
    headX: 0,
    headY: 0,
    tilt: 0,
    breath: 0,
  };
  let previous = 0;
  let nextBlink = 1500;
  let blinkStart = -1;
  let nextGlance = 2500;
  let glanceX = 0;
  let glanceY = 0;
  let nextNod = 3000;
  let nodStart = -1;

  return (now: number, mood: AvatarMood): AvatarPose => {
    const dt = previous ? Math.min((now - previous) / 1000, 0.05) : 0.016;
    previous = now;
    const t = now / 1000;
    const speaking = mood === "speaking";

    const mouth = track.sample(now);
    pose.open = ease(pose.open, mouth.open, dt, mouth.open > pose.open ? 28 : 20);
    pose.round = ease(pose.round, mouth.round, dt, 16);

    if (blinkStart < 0 && now > nextBlink) blinkStart = now;
    if (blinkStart >= 0) {
      const progress = (now - blinkStart) / 180;
      pose.blink = progress >= 1 ? 0 : Math.sin(progress * Math.PI);
      if (progress >= 1) {
        blinkStart = -1;
        nextBlink = now + (Math.random() < 0.15 ? 120 : 2200 + Math.random() * 3200);
      }
    }

    if (now > nextGlance) {
      const away = Math.random() < 0.35;
      glanceX = away ? (Math.random() - 0.5) * 4 : 0;
      glanceY = away ? (Math.random() - 0.5) * 1.5 : 0;
      nextGlance = now + (away ? 500 + Math.random() * 500 : 1800 + Math.random() * 2500);
    }
    pose.gazeX = ease(pose.gazeX, mood === "thinking" ? 4.5 : glanceX, dt, 14);
    pose.gazeY = ease(pose.gazeY, mood === "thinking" ? -2.5 : glanceY, dt, 14);

    if (mood === "listening" && nodStart < 0 && now > nextNod) nodStart = now;
    let nod = 0;
    if (nodStart >= 0) {
      const progress = (now - nodStart) / 1100;
      if (progress >= 1) {
        nodStart = -1;
        nextNod = now + 3500 + Math.random() * 3500;
      } else {
        nod = Math.sin(progress * Math.PI * 2) ** 2 * 6;
      }
    }

    const emphasis = speaking ? Math.max(0, Math.sin(t * 1.9) * Math.sin(t * 0.7)) : 0;
    const brow = speaking ? emphasis * 3.5 : mood === "thinking" ? 3 : 0;
    pose.brow = ease(pose.brow, brow, dt, 8);
    pose.smile = ease(pose.smile, mood === "listening" ? 1 : mood === "idle" ? 0.5 : 0, dt, 3);

    if (reducedMotion) {
      pose.headX = 0;
      pose.headY = 0;
      pose.tilt = 0;
      pose.breath = 0;
      return pose;
    }

    const energy = speaking ? 1 : 0;
    const headX = Math.sin(t * 0.43) * 2.4 + Math.sin(t * 1.27) * 2.2 * energy;
    const headY = Math.sin(t * 0.81) * 1.3 + (Math.sin(t * 2.3) * 1.6 + pose.open * 2) * energy + nod;
    const tilt =
      Math.sin(t * 0.31) * 0.006 +
      Math.sin(t * 1.13) * 0.011 * energy +
      (mood === "thinking" ? 0.024 : mood === "listening" ? -0.014 : 0);
    pose.headX = ease(pose.headX, headX, dt, 6);
    pose.headY = ease(pose.headY, headY, dt, 9);
    pose.tilt = ease(pose.tilt, tilt, dt, 4);
    pose.breath = (Math.sin((t * Math.PI * 2) / 4.2) + 1) / 2;
    return pose;
  };
}
