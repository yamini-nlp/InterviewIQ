export interface MouthShape {
  open: number;
  round: number;
}

interface Frame extends MouthShape {
  charIndex: number;
  start: number;
  duration: number;
}

const MS_PER_CHAR = 66;

const SHAPES: Array<[RegExp, number, number, number]> = [
  [/[a]/, 0.95, 0, 1.25],
  [/[e]/, 0.55, -0.5, 1.15],
  [/[iy]/, 0.38, -0.7, 1.05],
  [/[o]/, 0.75, 0.75, 1.25],
  [/[uw]/, 0.38, 1, 1.05],
  [/[mbp]/, 0, 0, 0.9],
  [/[fv]/, 0.1, -0.2, 0.9],
  [/[r]/, 0.3, 0.4, 0.8],
  [/[kghx]/, 0.36, 0, 0.75],
  [/[a-z0-9]/, 0.22, -0.15, 0.75],
  [/[.,;:!?]/, 0, 0, 3.2],
  [/\s/, 0.1, 0, 0.55],
];

const REST: MouthShape = { open: 0, round: 0 };

export class VisemeTrack {
  private frames: Frame[] = [];
  private total = 0;
  private origin = 0;
  private active = false;

  start(text: string, now: number, rate: number): void {
    let cursor = 0;
    this.frames = Array.from(text.toLowerCase()).map((char, charIndex) => {
      const shape = SHAPES.find(([pattern]) => pattern.test(char));
      const [, open, round, length] = shape || [null, 0.1, 0, 0.5];
      const duration = (length * MS_PER_CHAR) / rate;
      const frame = { charIndex, start: cursor, duration, open, round };
      cursor += duration;
      return frame;
    });
    this.total = cursor;
    this.origin = now;
    this.active = true;
  }

  sync(charIndex: number, now: number): void {
    const frame = this.frames.find((f) => f.charIndex >= charIndex);
    if (frame) this.origin = now - frame.start;
  }

  stop(): void {
    this.active = false;
  }

  sample(now: number): MouthShape {
    if (!this.active) return REST;
    const elapsed = now - this.origin;
    if (elapsed >= this.total) {
      return { open: 0.18 + 0.28 * Math.abs(Math.sin(now / 95) * Math.sin(now / 230)), round: 0 };
    }
    const frame = this.frames.find((f) => elapsed < f.start + f.duration);
    return frame ? { open: frame.open, round: frame.round } : REST;
  }
}
