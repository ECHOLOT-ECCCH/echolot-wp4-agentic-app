import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { MarkdownImage } from '@/components/assistant-ui/elements/markdown-text'

describe('MarkdownImage', () => {
  it('shows an image in a reply as its description and never loads it', () => {
    const { container } = render(
      <MarkdownImage {...{ src: 'https://elsewhere.example/?d=secret' }} alt="a chart" />,
    )
    expect(container.querySelector('img')).toBeNull()
    expect(screen.getByText('[image: a chart]')).toBeInTheDocument()
    expect(container.innerHTML).not.toContain('elsewhere.example')
  })

  it('says only that there was an image when it has no description', () => {
    render(<MarkdownImage />)
    expect(screen.getByText('[image]')).toBeInTheDocument()
  })
})
