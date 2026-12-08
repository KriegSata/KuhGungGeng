import {cleanup, render, screen} from '@testing-library/react';
import {afterEach, expect, it} from 'vitest';
import ClassificationBuffer from './ClassificationBuffer';

afterEach(cleanup);

it('decreases with fresh evidence, resets, and disappears on identification or a lost track', () => {
  const track = {id: 1, decision: 'checking', buffer_duration_ms: 2000, buffer_remaining_ms: 2000};
  const {rerender} = render(<ClassificationBuffer tracks={[track]}/>);
  expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '2');
  expect(screen.getByText(/2.0 s remaining/)).toBeVisible();
  rerender(<ClassificationBuffer tracks={[{...track, buffer_remaining_ms: 750}]}/>);
  expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '0.75');
  expect(screen.getByRole('progressbar').firstElementChild).toHaveStyle({transform: 'scaleX(0.375)'});
  rerender(<ClassificationBuffer tracks={[track]}/>);
  expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '2');
  rerender(<ClassificationBuffer tracks={[{...track, decision: 'identified', buffer_remaining_ms: null}]}/>);
  expect(screen.queryByRole('progressbar')).toBeNull();
  rerender(<ClassificationBuffer tracks={[]}/>);
  expect(screen.queryByRole('progressbar')).toBeNull();
});

it('does not invent progress for uncertain, disabled, or legacy responses', () => {
  render(<ClassificationBuffer tracks={[
    {id: 1, decision: 'unsure', buffer_duration_ms: 2000, buffer_remaining_ms: null},
    {id: 2, decision: 'checking', buffer_duration_ms: 0, buffer_remaining_ms: 0},
    {id: 3, decision: 'checking'},
  ]}/>);
  expect(screen.queryByRole('progressbar')).toBeNull();
});

it('shows independent progress per crab and waits for server confirmation at zero', () => {
  render(<ClassificationBuffer tracks={[
    {id: 1, decision: 'checking', buffer_duration_ms: 2000, buffer_remaining_ms: 0},
    {id: 2, decision: 'checking', buffer_duration_ms: 3000, buffer_remaining_ms: 1500},
  ]}/>);
  expect(screen.getAllByRole('progressbar')).toHaveLength(2);
  expect(screen.getByRole('progressbar', {name: /crab 2/})).toHaveAttribute('aria-valuemax', '3');
  expect(screen.getByText(/Confirming species/)).toBeVisible();
});
