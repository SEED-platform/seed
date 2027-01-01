import { HttpErrorResponse } from '@angular/common/http'
import { TestBed } from '@angular/core/testing'
import { firstValueFrom } from 'rxjs'
import type { Mock } from 'vitest'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { ErrorService } from './error.service'

describe('ErrorService', () => {
  let alert: Mock
  let service: ErrorService

  const shownMessage = async (error: unknown, status = 400) => {
    const response = new HttpErrorResponse({ error, status })
    await expect(firstValueFrom(service.handleError(response, 'Error saving'))).rejects.toThrow()
    expect(alert).toHaveBeenCalledOnce()
    return alert.mock.calls[0][0] as string
  }

  beforeEach(() => {
    alert = vi.fn().mockName('alert')
    TestBed.configureTestingModule({ providers: [{ provide: SnackBarService, useValue: { alert } }] })
    service = TestBed.inject(ErrorService)
  })

  it('shows a plain message unchanged', async () => {
    const message = 'Cycle "2024", starting 2024-01-01 12:00: invalid [end date]'
    expect(await shownMessage({ status: 'error', message })).toBe(message)
  })

  it('shows a plain text body unchanged', async () => {
    expect(await shownMessage('Bad request, try again')).toBe('Bad request, try again')
  })

  it('shows the message of a JSON body that was requested as text', async () => {
    const body = JSON.stringify({ success: false, message: 'Validation Error. Property 1 must have property_name' })
    expect(await shownMessage(body)).toBe('Validation Error. Property 1 must have property_name')
    alert.mockClear()
    expect(await shownMessage('[not JSON')).toBe('[not JSON')
  })

  it('shows each field with its messages', async () => {
    const errors = { name: ['This field is required.'], email: ['Enter a valid email address.', 'Too long.'] }
    expect(await shownMessage({ status: 'error', errors })).toBe('name: This field is required. email: Enter a valid email address. Too long.')
  })

  it('shows field errors with string values and errors without a field', async () => {
    const message = { non_field_errors: ['Dates overlap.'], start: 'Must be a date.' }
    expect(await shownMessage({ message })).toBe('Dates overlap. start: Must be a date.')
  })

  it('shows a list of messages', async () => {
    expect(await shownMessage({ errors: ['First problem.', 'Second problem.'] })).toBe('First problem. Second problem.')
  })

  it('shows the default message for bodies it cannot show', async () => {
    expect(await shownMessage({ message: { nested: { field: ['x'] } } })).toBe('Error saving')
    alert.mockClear()
    expect(await shownMessage({ status: 'error' })).toBe('Error saving')
    alert.mockClear()
    expect(await shownMessage('<!DOCTYPE html><html></html>', 500)).toBe('500: Error saving')
    alert.mockClear()
    expect(await shownMessage('x'.repeat(1001), 502)).toBe('502: Error saving')
  })

  it('shows the status and default message for HTML error pages', async () => {
    const djangoPage = '\n<!doctype html>\n<html lang="en">\n<head>\n  <title>Server Error (500)</title>\n</head>\n</html>\n'
    expect(await shownMessage(djangoPage, 500)).toBe('500: Error saving')
    alert.mockClear()
    const nginxPage = '<html>\r\n<head><title>502 Bad Gateway</title></head>\r\n<body></body>\r\n</html>\r\n'
    expect(await shownMessage(nginxPage, 502)).toBe('502: Error saving')
  })

  it('shows DRF error bodies', async () => {
    expect(await shownMessage({ detail: 'You do not have permission to perform this action.' }, 403)).toBe(
      'You do not have permission to perform this action.',
    )
    alert.mockClear()
    expect(await shownMessage({ name: ['This field is required.'], cycle: ['Invalid pk.'] })).toBe(
      'name: This field is required. cycle: Invalid pk.',
    )
    alert.mockClear()
    expect(await shownMessage(['Dates overlap.'])).toBe('Dates overlap.')
  })
})
