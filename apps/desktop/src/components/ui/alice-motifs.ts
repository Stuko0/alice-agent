/**
 * Four silhouettes from Alice's Wonderland, drawn as single closed outlines so
 * they can be resampled and interpolated into each other. Keep each motif to
 * one continuous subpath: the loader morphs point-by-point, and a second
 * subpath would make the interpolation jump across the gap.
 */
export interface AliceMotif {
  name: string
  /** Closed outline in a 100×100 viewBox. */
  path: string
}

export const ALICE_MOTIFS: readonly AliceMotif[] = [
  {
    name: 'vorpal',
    // Vorpal blade: tip, blade, crossguard, grip, pommel.
    path:
      'M50 8 C53 18 56 34 58 50 L64 52 C68 53 72 54 74 56 C75 57 75 59 74 60 ' +
      'L60 60 L60 76 C60 79 58 82 55 84 L50 87 L45 84 C42 82 40 79 40 76 ' +
      'L40 60 L26 60 C25 59 25 57 26 56 C28 54 32 53 36 52 L42 50 ' +
      'C44 34 47 18 50 8 Z'
  },
  {
    name: 'hat',
    // Mad Hatter top hat: crown, brim, and a slightly tilted band edge.
    path:
      'M50 16 C56 16 61 21 61 27 L61 44 L58 46 L58 62 C72 62 80 66 80 71 ' +
      'C80 77 68 80 50 80 C32 80 20 77 20 71 C20 66 28 62 39 62 ' +
      'L39 27 C39 21 44 16 50 16 Z'
  },
  {
    name: 'raven',
    // Perched raven: beak at the right, folded wing, tail and claws.
    path:
      'M62 34 L70 30 L64 38 C66 44 66 50 62 56 C66 60 68 64 70 70 ' +
      'L60 66 L56 76 L50 70 L46 80 L42 70 L34 74 L38 64 ' +
      'C32 60 28 52 30 44 C32 36 40 30 48 30 L52 24 L56 30 L62 34 Z'
  },
  {
    name: 'rose',
    // Rose bloom: five petal lobes around a tight centre.
    path:
      'M50 18 C57 18 63 21 66 26 C73 27 77 34 75 41 C81 46 79 55 73 59 ' +
      'C71 66 64 71 56 69 C51 74 43 73 39 68 C31 69 25 62 27 55 ' +
      'C21 50 23 41 29 38 C29 30 36 24 43 26 C45 21 47 18 50 18 Z'
  }
] as const
