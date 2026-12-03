import { describe, expect, it } from 'vitest'

import {
  botPasswordsUrl,
  countsText,
  defaultColumn,
  defaultProperty,
  defaultTemplate,
  ENTITY_TEMPLATE,
  violationText,
  writableProperties,
  writeQuestion,
} from '@/lib/neowiki'
import type { NeoWikiOrigin } from '@/lib/types'

const origin: NeoWikiOrigin = {
  wiki: 'https://wiki.example.org',
  schema: 'Person',
  account: 'Ana@bot',
  imported_at: '2026-12-03T10:00:00+00:00',
  count: 20,
  complete: true,
  schema_definition: {
    propertyDefinitions: {
      Name: { type: 'relation' },
      Note: { type: 'text' },
      Equivalent: { type: 'url', required: { value: true, severity: 'warning' } },
      Born: { type: 'date' },
    },
  },
}

describe('neowiki helpers', () => {
  it('offers the properties a write-back can set, the first url one first', () => {
    const properties = writableProperties(origin)
    expect(properties.map((p) => p.name)).toEqual(['Note', 'Equivalent', 'Born'])
    expect(defaultProperty(properties)).toBe('Equivalent')
    expect(defaultProperty([{ name: 'Note', type: 'text' }])).toBe('Note')
    expect(defaultProperty([])).toBe('')
  })

  it('takes the values from the first column of QIDs, else the first column', () => {
    expect(defaultColumn(['verdict', 'top_qid', 'qid2'])).toBe('top_qid')
    expect(defaultColumn(['name', 'Wikidata_QID'])).toBe('Wikidata_QID')
    expect(defaultColumn(['verdict', 'score'])).toBe('verdict')
    expect(defaultColumn([])).toBe('')
  })

  it('puts a QID into a url property as a Wikidata URI, anything else as it is', () => {
    expect(ENTITY_TEMPLATE).toBe('http://www.wikidata.org/entity/{value}')
    expect(defaultTemplate('top_qid', 'url')).toBe(ENTITY_TEMPLATE)
    expect(defaultTemplate('top_qid', 'text')).toBe('{value}')
    expect(defaultTemplate('verdict', 'url')).toBe('{value}')
  })

  it('names the outcomes in a fixed order', () => {
    expect(countsText({ no_value: 5, same: 3, write: 12 })).toBe(
      '12 to write · 3 already so · 5 no value',
    )
    expect(
      countsText({ missing: 1, conflict: 2, different: 1, refused: 0, written: 4, failed: 1 }),
    ).toBe(
      '4 written · 1 holds another value · 2 changed since the import · 1 no NeoWiki record · 1 failed',
    )
    expect(countsText({})).toBe('')
  })

  it('links to the bot passwords page and words the check and the question', () => {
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
        property: 'Equivalent',
        property_type: 'url',
        total: 20,
        counts: { write: 12 },
        examples: [],
      },
      origin,
    )
    expect(question).toContain('Write 12 values to NeoWiki at https://wiki.example.org')
    expect(question).toContain('Schema Person, property Equivalent?')
  })
})
