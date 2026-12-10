import '@testing-library/jest-dom/vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { App } from './App'

describe('research workspace', () => {
  it('labels development-safe synthetic mode', () => {
    render(<App />)
    expect(screen.getByText('Development-safe mode')).toBeInTheDocument()
    expect(screen.getByText('Synthetic sources only')).toBeInTheDocument()
  })

  it('does not show a result until a valid question is submitted', () => {
    render(<App />)
    const button = screen.getByRole('button', { name: /research/i })
    expect(button).toBeDisabled()
    fireEvent.change(screen.getByLabelText('Research question'), { target: { value: 'Identify missing evidence' } })
    fireEvent.click(button)
    expect(screen.getByText('Evidence analysis')).toBeInTheDocument()
    expect(screen.getByText('Unverified · synthetic')).toBeInTheDocument()
  })
})
