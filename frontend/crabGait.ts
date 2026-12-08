type Point = {x: number; y: number};

export type CrabLeg = {
  mask: string;
  hip: Point;
  knee: Point;
  foot: Point;
  phase: number;
};

export const plateWidth = 396;
export const plateHeight = 264;

const leftLegs: CrabLeg[] = [
  {
    mask: '0,95 91,118 125,112 124,135 65,137 0,171',
    hip: {x: 106, y: 130}, knee: {x: 39, y: 120}, foot: {x: 3, y: 158},
    phase: .04,
  },
  {
    mask: '0,171 65,137 124,135 135,151 60,171 0,235',
    hip: {x: 126, y: 155}, knee: {x: 64, y: 149}, foot: {x: 12, y: 215},
    phase: .50,
  },
  {
    mask: '0,235 60,171 135,151 147,167 78,203 38,264 0,264',
    hip: {x: 137, y: 171}, knee: {x: 76, y: 178}, foot: {x: 31, y: 255},
    phase: .00,
  },
  {
    mask: '38,264 78,203 147,167 170,166 169,264',
    hip: {x: 153, y: 172}, knee: {x: 111, y: 203}, foot: {x: 73, y: 253},
    phase: .54,
  },
];

const mirror = ({x, y}: Point) => ({x: plateWidth - x, y});
export const legs = [
  ...leftLegs,
  ...leftLegs.map(leg => ({
    mask: leg.mask.split(' ').map(pair => {
      const [x, y] = pair.split(',').map(Number);
      return (plateWidth - x) + ',' + y;
    }).join(' '),
    hip: mirror(leg.hip),
    knee: mirror(leg.knee),
    foot: mirror(leg.foot),
    phase: (leg.phase + .5) % 1,
  })),
];

export const clamp = (value: number) => Math.max(0, Math.min(1, value));
export const mix = (start: number, end: number, t: number) => start + (end - start) * t;
export const smoothstep = (t: number) => t * t * (3 - 2 * t);

export type CrabPose = {x: number; y: number; turn: number; size: number};
export type StageSize = {width: number; height: number; specimenWidth: number};
const radians = (degrees: number) => degrees * Math.PI / 180;

function rotate({x, y}: Point, angle: number): Point {
  const cos = Math.cos(angle);
  const sin = Math.sin(angle);
  return {x: x * cos - y * sin, y: x * sin + y * cos};
}

function groundPoint(foot: Point, pose: CrabPose, stage: StageSize): Point {
  const offset = rotate({x: foot.x - plateWidth / 2, y: foot.y - plateHeight / 2}, radians(pose.turn));
  const scale = stage.specimenWidth * pose.size / plateWidth;
  return {x: stage.width * pose.x / 100 + offset.x * scale, y: stage.height * pose.y / 100 + offset.y * scale};
}

export function stepTarget(
  leg: CrabLeg, progress: number, cycles: number, pose: CrabPose, stage: StageSize,
  groundPose: (progress: number) => CrabPose,
): Point {
  const cycle = progress * cycles + leg.phase;
  const phase = cycle - Math.floor(cycle);
  const stance = .62;
  const plantedAt = (Math.floor(cycle) - leg.phase + stance / 2) / cycles;
  const contact = groundPoint(leg.foot, groundPose(clamp(plantedAt)), stage);
  const swing = clamp((phase - stance) / (1 - stance));
  if (swing > 0) {
    const nextContact = groundPoint(leg.foot, groundPose(clamp(plantedAt + 1 / cycles)), stage);
    const reach = smoothstep(swing);
    contact.x = mix(contact.x, nextContact.x, reach);
    contact.y = mix(contact.y, nextContact.y, reach) - Math.sin(Math.PI * swing) * stage.specimenWidth * .036;
  }

  // Convert the ground contact back into plate coordinates. The body can
  // travel, turn and bob underneath it while the planted toe stays fixed.
  const scale = stage.specimenWidth * pose.size / plateWidth || 1;
  const local = rotate({
    x: (contact.x - stage.width * pose.x / 100) / scale,
    y: (contact.y - stage.height * pose.y / 100) / scale,
  }, -radians(pose.turn));
  const settle = smoothstep(clamp(Math.min(progress, 1 - progress) * cycles * 2));
  return {
    x: mix(leg.foot.x, local.x + plateWidth / 2, settle),
    y: mix(leg.foot.y, local.y + plateHeight / 2, settle),
  };
}

function segmentTransform(from: Point, to: Point, start: Point, end: Point): string {
  const original = {x: to.x - from.x, y: to.y - from.y};
  const target = {x: end.x - start.x, y: end.y - start.y};
  const squaredLength = original.x ** 2 + original.y ** 2;
  const a = (original.x * target.x + original.y * target.y) / squaredLength;
  const b = (original.x * target.y - original.y * target.x) / squaredLength;
  return 'matrix(' + [a, b, -b, a, start.x - a * from.x + b * from.y, start.y - b * from.x - a * from.y].join(' ') + ')';
}

export function bendLeg(leg: CrabLeg, target: Point) {
  const {hip, knee, foot} = leg;
  const upper = Math.hypot(knee.x - hip.x, knee.y - hip.y);
  const lower = Math.hypot(foot.x - knee.x, foot.y - knee.y);
  const dx = target.x - hip.x;
  const dy = target.y - hip.y;
  const distance = Math.hypot(dx, dy);
  const direction = {x: dx / distance, y: dy / distance};
  const reach = Math.min(distance, (upper + lower) * 1.16);
  const stretch = Math.max(1, reach / ((upper + lower) * .995));
  const along = ((upper * stretch) ** 2 - (lower * stretch) ** 2 + reach ** 2) / (2 * reach);
  const bend = Math.sqrt(Math.max(0, (upper * stretch) ** 2 - along ** 2));
  const side = Math.sign((foot.x - hip.x) * (knee.y - hip.y) - (foot.y - hip.y) * (knee.x - hip.x));
  const joint = {
    x: hip.x + direction.x * along - direction.y * bend * side,
    y: hip.y + direction.y * along + direction.x * bend * side,
  };
  const toe = {x: hip.x + direction.x * reach, y: hip.y + direction.y * reach};
  return [segmentTransform(hip, knee, hip, joint), segmentTransform(knee, foot, joint, toe)];
}
