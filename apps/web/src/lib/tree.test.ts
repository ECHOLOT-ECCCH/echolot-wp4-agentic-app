import { describe, expect, it } from 'vitest'

import { flatten, listColumns, pathText } from '@/lib/tree'

const person = {
  Label: 'Pío Baroja',
  Equivalent: 'http://www.wikidata.org/entity/Q220980',
  Name: [{ Name: 'Pío Baroja', _neowiki: { subject: 's1' } }],
  Identifier: [
    { Type: 'VIAF', Value: '71394592' },
    { Type: 'GND', Value: '118652508' },
  ],
  Gender: [{ Label: 'male', URL: 'http://www.wikidata.org/entity/Q6581097' }],
  Birth: [
    { 'Location of Birth': [{ Label: 'San Sebastián', 'Located in': [{ Label: 'Spain' }] }] },
  ],
  _neowiki: { subject: 's0' },
}

describe('records as trees', () => {
  it('names each value by the path a table would give it, as the server does', () => {
    expect(Object.fromEntries(flatten(person))).toEqual({
      Label: ['Pío Baroja'],
      Equivalent: ['http://www.wikidata.org/entity/Q220980'],
      Name: ['Pío Baroja'],
      'Identifier · Type': ['VIAF', 'GND'],
      'Identifier · Value': ['71394592', '118652508'],
      Gender: ['male'],
      'Gender · URL': ['http://www.wikidata.org/entity/Q6581097'],
      'Birth · Location of Birth': ['San Sebastián'],
      'Birth · Location of Birth · Located in': ['Spain'],
    })
    expect(pathText(person, 'Identifier · Type')).toBe('VIAF; GND')
    expect(pathText(person, 'Death')).toBeNull()
  })

  it('lists the label, then the chosen fields or the first few', () => {
    const paths = ['Label', 'Equivalent', 'Name', 'Gender', 'Gender · URL']
    expect(listColumns(paths, ['Gender'])).toEqual(['Label', 'Gender'])
    expect(listColumns(paths, undefined)).toEqual(['Label', 'Equivalent', 'Name', 'Gender'])
    expect(listColumns(['a', 'b'], [])).toEqual([])
  })
})
