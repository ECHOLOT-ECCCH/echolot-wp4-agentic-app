import { describe, expect, it } from 'vitest'

import {
  botPasswordsUrl,
  countsText,
  ENTITY_TEMPLATE,
  mappableFields,
  pendingCount,
  violationText,
  writeQuestion,
} from '@/lib/neowiki'
import type { NeoWikiOrigin, NeoWikiSchemaShape } from '@/lib/types'

const origin: NeoWikiOrigin = {
  wiki: 'https://wiki.example.org',
  schema: 'Person',
  account: 'Ana@bot',
  imported_at: '2026-12-03T10:00:00+00:00',
  count: 20,
  complete: true,
}

const person: NeoWikiSchemaShape = {
  schema_name: 'Person',
  description: null,
  dependent: false,
  properties: [
    {
      name: 'Name',
      type: 'relation',
      part_of_the_record: ['Name'],
      fields: [{ name: 'Name', type: 'text', required: true }],
    },
    { name: 'Equivalent', type: 'url', required: true },
    {
      name: 'Birth',
      type: 'relation',
      part_of_the_record: ['Birth'],
      fields: [
        { name: 'Date', type: 'date', column: 'Birth · Date' },
        {
          name: 'Location of Birth',
          type: 'relation',
          column: 'Birth · Location of Birth',
          links_to: ['Place'],
        },
      ],
    },
    { name: 'Gender', type: 'relation', links_to: ['Gender Types'] },
  ],
  links: { Gender: ['Gender Types'], 'Birth · Location of Birth': ['Place'] },
  linked_records: {},
}

describe('neowiki helpers', () => {
  it('offers the record’s own values and its parts’ fields to a mapping, by path', () => {
    expect(mappableFields(person).map((f) => f.path)).toEqual([
      'Name',
      'Equivalent',
      'Birth · Date',
    ])
  })

  it('names the outcomes in a fixed order, and counts what would be written', () => {
    expect(countsText({ no_value: 5, same: 3, write: 12, remove: 1 })).toBe(
      '12 to write · 1 to remove · 3 already so · 5 no value',
    )
    expect(
      countsText({ missing: 1, conflict: 2, different: 1, refused: 0, written: 4, failed: 1 }),
    ).toBe(
      '4 written · 1 holding another value, kept · 1 not in the record · 2 changed since the import · 1 failed',
    )
    expect(countsText({})).toBe('')
    expect(pendingCount({ write: 2, replace: 1, add: 1, remove: 1, same: 9 })).toBe(5)
  })

  it('links to the bot passwords page and words the check and the question', () => {
    expect(ENTITY_TEMPLATE).toBe('http://www.wikidata.org/entity/{qid}')
    expect(botPasswordsUrl('https://wiki.example.org/')).toBe(
      'https://wiki.example.org/index.php/Special:BotPasswords',
    )
    expect(
      violationText({ property: 'Equivalent', code: 'required', severity: 'warning', records: 20 }),
    ).toBe('Equivalent required (warning) in 20 records')
    const question = writeQuestion(
      {
        wiki: 'https://wiki.example.org',
        schema_name: 'Person',
        mapping_version: 3,
        rows: [],
        records: 20,
        changes: 20,
        counts: { write: 12, same: 8 },
        rules: [],
        examples: [],
      },
      origin,
    )
    expect(question).toBe(
      'Write to NeoWiki at https://wiki.example.org by mapping version 3: 12 to write · 8 already ' +
        'so? Each change is an edit under your NeoWiki account.',
    )
  })
})
