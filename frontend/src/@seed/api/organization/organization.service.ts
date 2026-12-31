import type { HttpErrorResponse } from '@angular/common/http'
import { HttpClient } from '@angular/common/http'
import { inject, Injectable } from '@angular/core'
import { TranslocoService } from '@jsverse/transloco'
import type { Observable } from 'rxjs'
import { catchError, EMPTY, filter, forkJoin, map, of, ReplaySubject, switchMap, tap, throwError, withLatestFrom } from 'rxjs'
import { ErrorService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import type { InventoryType, ViewResponse } from 'app/modules/inventory/inventory.types'
import { naturalSort } from '../../utils'
import { withoutAgentResult } from '../agent/agent-result-store'
import { InventoryService } from '../inventory'
import type { ProgressResponse } from '../progress'
import type { CurrentUser } from '../user'
import { UserService } from '../user'
import type {
  AccessLevelInstance,
  AccessLevelsByDepth,
  AccessLevelTree,
  AccessLevelTreeResponse,
  AddUserToOrgResponse,
  AdminOrganization,
  AdminOrganizationsResponse,
  BriefOrganization,
  CanDeleteInstanceResponse,
  CreateAccessLevelInstanceRequest,
  CreateOrganizationResponse,
  EditAccessLevelInstanceRequest,
  EditAccessLevelInstanceResponse,
  FilterByViewsResponse,
  MatchingCriteriaColumnsResponse,
  Organization,
  OrganizationResponse,
  OrganizationSettings,
  OrganizationsResponse,
  OrganizationUser,
  OrganizationUserResponse,
  OrganizationUserSettings,
  OrganizationUsersResponse,
  QueryThresholdResponse,
  SharedField,
  SharedFieldsResponse,
  StartSavingAccessLevelInstancesRequest,
  UpdateAccessLevelsRequest,
  UpdateAccessLevelsResponse,
  UploadAccessLevelInstancesResponse,
} from './organization.types'

@Injectable({ providedIn: 'root' })
export class OrganizationService {
  private _httpClient = inject(HttpClient)
  private _errorService = inject(ErrorService)
  private _snackBar = inject(SnackBarService)
  private _transloco = inject(TranslocoService)
  private _userService = inject(UserService)

  private _organizations = new ReplaySubject<BriefOrganization[]>(1)
  private _currentOrganization = new ReplaySubject<Organization>(1)
  private _organizationUsers = new ReplaySubject<OrganizationUser[]>(1)
  private _accessLevelTree = new ReplaySubject<AccessLevelTree>(1)
  private _accessLevelInstancesByDepth = new ReplaySubject<AccessLevelsByDepth>(1)
  private _inventoryService = inject(InventoryService)
  private _currentOrganizationId: number

  organizations$ = this._organizations.asObservable()
  currentOrganization$ = this._currentOrganization.asObservable()
  organizationUsers$ = this._organizationUsers.asObservable()
  accessLevelTree$ = this._accessLevelTree.asObservable()
  accessLevelInstancesByDepth$ = this._accessLevelInstancesByDepth.asObservable()

  constructor() {
    // Fetch current org data whenever user org id changes
    this._userService.currentOrganizationId$
      .pipe(
        tap((organizationId) => {
          this._currentOrganizationId = organizationId
        }),
        // The error is already shown, and would otherwise end the stream, so later switches would load nothing
        switchMap((organizationId) => this._reload(organizationId).pipe(catchError(() => EMPTY))),
      )
      .subscribe()
  }

  get(organizationId?: number): Observable<Organization[]> | Observable<Organization> {
    if (organizationId) {
      return this.getById(organizationId)
    } else {
      return this._get(false) as Observable<Organization[]>
    }
  }

  getBrief(): Observable<BriefOrganization[]> {
    return this._get(true)
  }

  getById(organizationId: number): Observable<Organization> {
    const url = `/api/v3/organizations/${organizationId}/`
    return this._httpClient.get<OrganizationResponse>(url).pipe(
      map((or) => {
        if (this._isCurrent(organizationId)) this._currentOrganization.next(or.organization)
        return or.organization
      }),
      catchError((error: HttpErrorResponse) => {
        // TODO need to figure out error handling
        return this._errorService.handleError(error, this._transloco.translate('Error fetching organization'))
      }),
    )
  }

  /**
   * gets the fields currently marked as publicly shared for an org (Public Data Sharing page)
   */
  getSharedFields(organizationId: number): Observable<SharedField[]> {
    const url = `/api/v3/organizations/${organizationId}/shared_fields/`
    return this._httpClient.get<SharedFieldsResponse>(url).pipe(
      map((response) => response.public_fields),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching shared fields'))
      }),
    )
  }

  /**
   * gets the public query threshold for an org (Public Data Sharing page)
   */
  getQueryThreshold(organizationId: number): Observable<number> {
    const url = `/api/v3/organizations/${organizationId}/query_threshold/`
    return this._httpClient.get<QueryThresholdResponse>(url).pipe(
      map((response) => response.query_threshold),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching query threshold'))
      }),
    )
  }

  getOrganizationUsers(organizationId: number): Observable<OrganizationUser[]> {
    const url = `/api/v3/organizations/${organizationId}/users/`
    return this._httpClient.get<OrganizationUsersResponse>(url).pipe(
      map((response) => response.users.sort((a, b) => naturalSort(a.last_name, b.last_name))),
      tap((users) => {
        if (this._isCurrent(organizationId)) this._organizationUsers.next(users)
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching organization users'))
      }),
    )
  }

  /**
   * Saves the settings, without an inventory agent result's filters and sorts, which last only for the browser tab
   */
  updateOrganizationUser(orgUserId: number, orgId: number, settings: Record<string, unknown>): Observable<OrganizationUserResponse> {
    const data = { settings: withoutAgentResult(orgUserId, settings as OrganizationUserSettings) }
    const url = `/api/v4/organization_users/${orgUserId}/?organization_id=${orgId}`
    return this._httpClient.put<OrganizationUserResponse>(url, data).pipe(
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error updating organization user'))
      }),
    )
  }

  getAccessLevelTree(organizationId: number): Observable<AccessLevelTree> {
    const url = `/api/v3/organizations/${organizationId}/access_levels/tree/`
    return this._httpClient.get<AccessLevelTreeResponse>(url).pipe(
      map(({ access_level_names, access_level_tree }) => ({
        accessLevelNames: access_level_names,
        accessLevelTree: this._sortAccessLevelInstances(access_level_tree),
      })),
      tap((accessLevelTree) => {
        this._setAccessLevelTree(organizationId, accessLevelTree)
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching organization access level tree'))
      }),
    )
  }

  updateAccessLevels(organizationId: number, accessLevelNames: string[]) {
    const url = `/api/v3/organizations/${organizationId}/access_levels/access_level_names/`
    const data: UpdateAccessLevelsRequest = { access_level_names: accessLevelNames }
    return this._httpClient.post<UpdateAccessLevelsResponse>(url, data).pipe(
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error renaming access level instance'))
      }),
      switchMap(() => this._reload(organizationId)),
    )
  }

  createAccessLevelInstance(organizationId: number, parentAccessLevelInstanceId: number, name: string) {
    const url = `/api/v3/organizations/${organizationId}/access_levels/add_instance/`
    const data: CreateAccessLevelInstanceRequest = {
      name,
      parent_id: parentAccessLevelInstanceId,
    }
    return this._httpClient.post<AccessLevelTreeResponse>(url, data).pipe(
      map(({ access_level_names, access_level_tree }) => ({
        accessLevelNames: access_level_names,
        accessLevelTree: this._sortAccessLevelInstances(access_level_tree),
      })),
      tap((accessLevelTree) => {
        this._setAccessLevelTree(organizationId, accessLevelTree)
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error renaming access level instance'))
      }),
    )
  }

  editAccessLevelInstance(organizationId: number, accessLevelInstanceId: number, name: string) {
    const url = `/api/v3/organizations/${organizationId}/access_levels/${accessLevelInstanceId}/edit_instance/`
    const data: EditAccessLevelInstanceRequest = { name }
    return this._httpClient.put<EditAccessLevelInstanceResponse>(url, data).pipe(
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error renaming access level instance'))
      }),
      switchMap(() => this._reload(organizationId)),
    )
  }

  filterAccessLevelsByViews(orgId: number, type: InventoryType, viewIds: number[]): Observable<number[]> {
    const url = `/api/v3/organizations/${orgId}/access_levels/filter_by_views/`
    const data = { inventory_type: type, view_ids: viewIds }
    return this._httpClient.post<FilterByViewsResponse>(url, data).pipe(
      map(({ access_level_instance_ids }) => access_level_instance_ids),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error filtering access levels by views'))
      }),
    )
  }

  canDeleteAccessLevelInstance(organizationId: number, accessLevelInstanceId: number) {
    const url = `/api/v3/organizations/${organizationId}/access_levels/${accessLevelInstanceId}/can_delete_instance/`
    return this._httpClient.get<CanDeleteInstanceResponse>(url).pipe(
      map(({ can_delete, reasons }) => (can_delete ? { canDelete: can_delete } : { canDelete: can_delete, reasons })),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching access level instance delete status'))
      }),
    )
  }

  deleteAccessLevelInstance(organizationId: number, accessLevelInstanceId: number) {
    const url = `/api/v3/organizations/${organizationId}/access_levels/${accessLevelInstanceId}/delete_instance/`
    return this._httpClient.delete(url).pipe(
      catchError((error: HttpErrorResponse) => {
        // The backend returns 204 with a JSON body, which violates HTTP spec and crashes
        // the dev proxy parser. The delete still succeeds on the backend, so reload as usual.
        if (error.status === 0 || error.status === 204) return of(null)
        return this._errorService.handleError(error, this._transloco.translate('Failed to delete Access Level Instance'))
      }),
      switchMap(() => this._reload(organizationId)),
    )
  }

  uploadAccessLevelInstances(organizationId: number, file: File) {
    const url = `/api/v3/organizations/${organizationId}/access_levels/importer/`
    const formData = new FormData()
    formData.append('file', file, file.name)
    return this._httpClient.put<UploadAccessLevelInstancesResponse>(url, formData, {
      reportUploadProgress: true,
      observe: 'events',
    })
  }

  startSavingAccessLevelInstances(organizationId: number, filename: string) {
    const url = `/api/v3/organizations/${organizationId}/access_levels/start_save_data/`
    const data: StartSavingAccessLevelInstancesRequest = { filename }
    return this._httpClient.post<ProgressResponse>(url, data)
  }

  // TODO add response type
  deleteOrganizationUser(userId: number, organizationId: number) {
    const url = `/api/v3/organizations/${organizationId}/users/${userId}/remove/`
    return this._httpClient.delete(url).pipe(
      tap(() => {
        this._snackBar.success(this._transloco.translate('Member removed from organization'))
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error removing member from organization'))
      }),
    )
  }

  copyOrgForUpdate(org: Organization): OrganizationSettings {
    // TODO bad deep copy
    const o = JSON.parse(JSON.stringify(org)) as OrganizationSettings
    o.default_reports_x_axis_options = org.default_reports_x_axis_options.map((option) => option.id)
    o.default_reports_y_axis_options = org.default_reports_y_axis_options.map((option) => option.id)
    return o
  }

  updateSettings(org: Organization): Observable<void> {
    const url = `/api/v3/organizations/${org.id}/save_settings/`
    return this._httpClient.put<OrganizationResponse>(url, { organization: this.copyOrgForUpdate(org) }).pipe(
      tap(() => {
        this._get(true).subscribe()
        this._userService.getCurrentUser().subscribe()
      }),
      map(() => {
        this._snackBar.success(this._transloco.translate('Organization Settings Updated'))
        this.getById(org.id).subscribe((o) => {
          return of(o)
        })
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error updating organization settings'))
      }),
    )
  }

  resetPasswords(orgId: number): Observable<unknown> {
    const url = `/api/v3/organizations/${orgId}/reset_all_passwords/`
    return this._httpClient.post(url, {}).pipe(
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error resetting passwords'))
      }),
    )
  }

  getMatchingCriteriaColumns(
    orgId: number,
    inventoryType: InventoryType | null = null,
  ): Observable<MatchingCriteriaColumnsResponse | string[]> {
    const url = `/api/v3/organizations/${orgId}/matching_criteria_columns/`
    return this._httpClient.get<MatchingCriteriaColumnsResponse>(url).pipe(
      map((response) => {
        if (inventoryType === 'properties') return response.PropertyState
        if (inventoryType === 'taxlots') return response.TaxLotState
        return response
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching matching columns'))
      }),
    )
  }

  getViewDisplayField(viewId: number, type: InventoryType): Observable<string> {
    return this.currentOrganization$.pipe(
      switchMap((org: Organization) => this._inventoryService.getView(org.org_id, viewId, type).pipe(map((view) => ({ org, view })))),
      map(({ org, view }: { org: Organization; view: ViewResponse }) => {
        const displayFieldKey = type === 'taxlots' ? org.taxlot_display_field : org.property_display_field
        // Check top-level state first, then extra_data (for extra data columns like "Nick Name")
        const displayField = (view.state[displayFieldKey] ?? view.state.extra_data?.[displayFieldKey]) as string
        const defaultName
          = type === 'taxlots'
            ? this._transloco.translate('Tax Lot {{id}}', { id: view.taxlot.id })
            : this._transloco.translate('Property {{id}}', { id: view.property.id })
        return displayField || defaultName
      }),
    )
  }

  getAllOrganizations(): Observable<AdminOrganization[]> {
    const url = '/api/v3/organizations/'
    return this._httpClient.get<AdminOrganizationsResponse>(url).pipe(
      map(({ organizations }) => organizations.toSorted((a, b) => naturalSort(a.name, b.name))),
      catchError((error: HttpErrorResponse) => {
        // The server answers 401 if there are none
        if (error.status === 401) return of([])
        return this._errorService.handleError(error, this._transloco.translate('Error fetching all organizations'))
      }),
    )
  }

  createOrganization(userId: number, organizationName: string): Observable<CreateOrganizationResponse> {
    const url = '/api/v3/organizations/'
    return this._httpClient.post<CreateOrganizationResponse>(url, { user_id: userId, organization_name: organizationName }).pipe(
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error creating organization'))
      }),
    )
  }

  deleteOrganization(orgId: number): Observable<ProgressResponse> {
    const url = `/api/v3/organizations/${orgId}/`
    return this._httpClient.delete<ProgressResponse>(url).pipe(
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error deleting organization'))
      }),
    )
  }

  /**
   * Refresh the user's organizations after a deletion. If the current one was deleted, the server switches the user to
   * another one, so load that. If there is no other, start over, so that nothing keeps using the deleted one. The main
   * layout then asks the user to create one
   */
  refreshAfterDeletion(): Observable<CurrentUser> {
    return this.getBrief().pipe(
      withLatestFrom(this._userService.currentUser$),
      filter(([organizations, { org_id }]) => Boolean(org_id) && !organizations.some(({ id }) => id === org_id)),
      switchMap(() => this._userService.getCurrentUser()),
      tap(({ org_id }) => {
        if (!org_id) location.reload()
      }),
    )
  }

  deleteOrganizationInventory(orgId: number): Observable<ProgressResponse> {
    const url = `/api/v3/organizations/${orgId}/inventory/`
    return this._httpClient.delete<ProgressResponse>(url).pipe(
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error deleting organization inventory'))
      }),
    )
  }

  addUserToOrganization(orgId: number, userId: number): Observable<AddUserToOrgResponse> {
    const url = `/api/v3/organizations/${orgId}/users/${userId}/add/`
    return this._httpClient.put<AddUserToOrgResponse>(url, {}).pipe(
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error adding user to organization'))
      }),
    )
  }

  // Whether the shared streams (which only hold the current organization's data) should get this organization's
  private _isCurrent(organizationId: number): boolean {
    return organizationId === this._currentOrganizationId
  }

  private _setAccessLevelTree(organizationId: number, tree: AccessLevelTree) {
    if (!this._isCurrent(organizationId)) return
    this._accessLevelTree.next(tree)
    this._accessLevelInstancesByDepth.next(this._calculateAccessLevelInstancesByDepth(tree.accessLevelTree))
  }

  /*
   * Loads the organization, its users, and its access level tree, which all show access levels. Other services reload what
   * they keep (e.g., goals) with the organization. Changes to access levels wait for it, so that no page opens with the
   * previous ones.
   */
  private _reload(organizationId: number) {
    return forkJoin([this.getById(organizationId), this.getOrganizationUsers(organizationId), this.getAccessLevelTree(organizationId)])
  }

  private _sortAccessLevelInstances(tree: AccessLevelInstance[]): AccessLevelInstance[] {
    return tree
      .map((instance) => ({
        ...instance,
        ...(instance.children ? { children: this._sortAccessLevelInstances(instance.children) } : {}),
      }))
      .sort((a, b) => naturalSort(a.name, b.name))
  }

  /*
   * Transform access level tree into a more usable format
   */
  private _calculateAccessLevelInstancesByDepth(
    tree: AccessLevelInstance[],
    depth = 0,
    result: AccessLevelsByDepth = {},
  ): AccessLevelsByDepth {
    if (!tree) return result
    if (!result[depth]) result[depth] = []
    for (const { children, id, name } of tree) {
      result[depth].push({ id, name })
      this._calculateAccessLevelInstancesByDepth(children, depth + 1, result)
    }
    // Sort each depth by name
    for (const depth in result) {
      result[depth].sort((a, b) => naturalSort(a.name, b.name))
    }
    return result
  }

  private _get(brief = false): Observable<(BriefOrganization | Organization)[]> {
    const url = brief ? '/api/v3/organizations/?brief=true' : '/api/v3/organizations/'
    return this._httpClient.get<OrganizationsResponse>(url).pipe(
      catchError((error: HttpErrorResponse) => {
        // The API responds with a 401 to users who have no organizations. The main layout asks them to create one
        if (!brief || error.status !== 401) return throwError(() => error)
        return of<OrganizationsResponse>({ organizations: [] })
      }),
      map(({ organizations }) => {
        return organizations.toSorted((a, b) => naturalSort(a.name, b.name))
      }),
      tap((organizations) => {
        // TODO not sure if we actually want to cache this in the replaySubject
        if (brief) {
          this._organizations.next(organizations)
        }
      }),
    )
  }
}
