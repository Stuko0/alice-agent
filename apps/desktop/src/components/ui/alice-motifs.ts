/**
 * Four silhouettes from Alice's Wonderland, drawn as single closed outlines so
 * they can be resampled and interpolated into each other. Keep each motif's
 * main path to one continuous subpath: the loader morphs point-by-point, and a
 * second subpath would make the interpolation jump across the gap.
 *
 * `detail` adds the line-art that makes each drawing recognisable at rest
 * (Vorpal's engraving, the Hatter's card, the raven's wing and eye, the rose's
 * spiral, stem and leaf). It is not morphed; the loader fades it in while the
 * motif holds and out while the silhouette is in flight.
 */
export interface AliceMotif {
  name: string
  /** Closed silhouette in a 100×100 viewBox. */
  path: string
  /** Extra line-art shown while this motif is at rest. */
  detail?: string
}

export const ALICE_MOTIFS: readonly AliceMotif[] = [
  {
    name: 'vorpal',
    // Vorpal blade: pointed blade, collar, grip and pommel.
    path:
      'M50 6 C54 18 58 34 60 46 L64 50 L64 54 L60 54 L60 58 L66 62 ' +
      'L66 78 C66 82 58 87 50 88 C42 87 34 82 34 78 L34 62 L40 58 ' +
      'L40 54 L36 54 L36 50 L40 46 C42 34 46 18 50 6 Z',
    // Engraved floral scrollwork down the blade.
    detail:
      'M52 16 C58 24 46 30 52 38 C58 46 46 52 50 58 ' +
      'M46 24 C42 28 46 32 42 36'
  },
  {
    name: 'hat',
    // Mad Hatter top hat: tapered crown, band edge and wide brim.
    path:
      'M38 22 C38 16 43 12 50 12 C57 12 62 16 62 22 L62 58 ' +
      'C72 58 82 62 82 70 C82 78 68 82 50 82 C32 82 18 78 18 70 ' +
      'C18 62 28 58 38 58 Z',
    // Hat band and the playing card tucked into it.
    detail: 'M38 46 L62 46 M52 44 L64 50 L60 58 L48 52 Z'
  },
  {
    name: 'raven',
    // Perched raven: beak, round head, folded wing, tail and claws.
    path:
      'M22 38 L34 30 C40 27 47 28 52 33 L64 42 L72 58 L58 62 ' +
      'L54 76 L46 72 C40 68 36 62 34 56 C30 50 26 44 22 38 Z',
    // Wing feather line, eye and the two straight claws.
    detail:
      'M42 42 C48 46 52 52 50 60 ' +
      'M46 36 m-1.5 0 a1.5 1.5 0 1 0 3 0 a1.5 1.5 0 1 0 -3 0 ' +
      'M42 72 L42 82 M42 82 L36 82 M48 72 L48 82 M48 82 L54 82'
  },
  {
    name: 'rose',
    // Rose bloom: five petal lobes around a tight centre.
    path:
      'M50 14 C57 14 63 18 65 24 C71 26 75 32 73 38 C78 44 76 52 70 56 ' +
      'C68 62 62 66 56 64 C51 69 43 69 38 64 C32 66 26 62 24 56 ' +
      'C18 52 16 44 21 38 C19 32 23 26 29 24 C31 18 37 14 44 15 ' +
      'C46 14 48 14 50 14 Z',
    // Spiral centre, stem and a single leaf.
    detail:
      'M50 30 C56 30 60 34 60 40 C60 46 54 49 50 47 ' +
      'C46 45 45 41 48 38 C51 35 55 37 55 40 ' +
      'M50 64 L50 88 M50 76 C44 74 40 70 38 66 C42 68 46 70 50 72'
  }
] as const
