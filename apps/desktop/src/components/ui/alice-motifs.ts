/**
 * Alice's four loader marks, drawn as line art rather than filled silhouettes.
 *
 * Every motif carries the same number of strokes so the loader can morph them
 * stroke-by-stroke: a blade line becomes a hat brim line, a wing becomes a
 * rose petal, and so on. Closed strokes end in `Z`; open strokes stay open.
 *
 * The shapes are deliberately simplified versions of the reference drawings:
 * Vorpal's engraved curved blade, the Hatter's carded top hat, the raven's
 * beak/wing/tail/legs, and the rose's spiral bloom with stem and leaf.
 */
export interface AliceMotif {
  name: string
  /** Same count and order across every motif. */
  strokes: readonly string[]
}

const VORPAL_BLADE =
  'M50 4 C57 18 63 34 65 48 L65 53 L35 53 C37 34 43 18 50 4 Z'
const VORPAL_HANDLE =
  'M44 53 L44 56 L36 59 L36 78 C36 83 43 87 50 88 C57 87 64 83 64 78 L64 59 L56 56 L56 53 Z'

const HAT_CROWN =
  'M38 22 C38 16 43 12 50 12 C57 12 62 16 62 22 L62 58 L38 58 Z'
const HAT_BRIM =
  'M38 58 C28 58 18 62 18 70 C18 78 32 82 50 82 C68 82 82 78 82 70 C82 62 72 58 62 58'

const RAVEN_BODY =
  'M22 38 L34 30 C40 27 47 28 52 33 C56 38 58 44 56 50 L58 58 L54 76 L46 72 ' +
  'C40 68 36 62 34 56 C30 50 26 44 22 38 Z'

const ROSE_BLOOM =
  'M50 14 C57 14 63 18 65 24 C71 26 75 32 73 38 C78 44 76 52 70 56 ' +
  'C68 62 62 66 56 64 C51 69 43 69 38 64 C32 66 26 62 24 56 ' +
  'C18 52 16 44 21 38 C19 32 23 26 29 24 C31 18 37 14 44 15 C46 14 48 14 50 14 Z'

export const ALICE_MOTIFS: readonly AliceMotif[] = [
  {
    name: 'vorpal',
    strokes: [
      VORPAL_BLADE,
      VORPAL_HANDLE,
      // Engraved vine down the blade.
      'M52 13 C58 21 48 27 54 35 C60 43 50 49 52 52',
      // Leaf on the vine.
      'M47 25 C43 29 47 33 43 37',
      // Crossguard line.
      'M40 53 L60 53',
      // Second flourish.
      'M45 17 C41 21 45 25 41 29'
    ]
  },
  {
    name: 'hat',
    strokes: [
      HAT_CROWN,
      HAT_BRIM,
      // Hat band.
      'M38 46 L62 46',
      // Playing card tucked into the band.
      'M52 44 L64 50 L60 58 L48 52 Z',
      // Inner brim line.
      'M22 70 C22 76 34 79 50 79 C66 79 78 76 78 70',
      // Top of the crown.
      'M38 22 C42 18 58 18 62 22'
    ]
  },
  {
    name: 'raven',
    strokes: [
      RAVEN_BODY,
      // Folded wing and feathers.
      'M40 40 C48 44 54 52 52 62 C58 64 64 66 70 68',
      // Tail.
      'M52 62 L54 76 L60 82',
      // Left claw.
      'M42 72 L42 84 L36 84',
      // Right claw.
      'M48 72 L48 84 L54 84',
      // Eye.
      'M45 35 m-1.2 0 a1.2 1.2 0 1 0 2.4 0 a1.2 1.2 0 1 0 -2.4 0'
    ]
  },
  {
    name: 'rose',
    strokes: [
      ROSE_BLOOM,
      // Spiral centre.
      'M50 30 C56 30 60 34 60 40 C60 46 54 49 50 47 C46 45 45 41 48 38 C51 35 55 37 55 40',
      // Stem.
      'M50 64 L50 88',
      // Leaf.
      'M50 76 C44 74 40 70 38 66 C42 68 46 70 50 72',
      // Inner petal lines.
      'M38 30 C34 34 34 42 38 46',
      'M62 30 C66 34 66 42 62 46'
    ]
  }
] as const
