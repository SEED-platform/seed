/**
 * SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
 * See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
 */
describe('controller: email_templates_controller', () => {
  let $rootScope;
  let $scope;
  let modified_service;
  let Notification;
  let saving;
  let template;

  beforeEach(() => {
    module('SEED');
    inject((_$httpBackend_) => {
      _$httpBackend_.whenGET(/^\/static\/seed\/locales\/.*\.json/).respond(200, {});
    });
    inject(($controller, _$rootScope_, $q, _modified_service_, postoffice_service, _Notification_) => {
      $rootScope = _$rootScope_;
      modified_service = _modified_service_;
      Notification = _Notification_;
      template = {
        id: 1, name: 'Welcome', subject: 'Hello', html_content: '<p>Saved</p>', content: 'Saved'
      };

      spyOn(postoffice_service, 'update_template').and.callFake(() => {
        saving = $q.defer();
        return saving.promise;
      });
      spyOn(Notification, 'primary');
      spyOn(Notification, 'error');

      $scope = $rootScope.$new();
      $controller('email_templates_controller', {
        $scope,
        auth_payload: { auth: {} },
        organization_payload: { organization: { id: 4 } },
        templates_payload: [template],
        current_template: template
      });
      $rootScope.$digest();
    });
  });

  const edit = (html_content) => {
    $scope.temp.html_content = html_content;
    $scope.set_modified();
  };

  it('keeps edits made while saving unsaved', () => {
    edit('<p>First</p>');
    $scope.saveTemplate();
    expect(modified_service.isModified()).toBe(false);
    // one save at a time, so a failed save can't overwrite a later one
    expect($scope.saving).toBe(true);

    edit('<p>Second</p>');
    saving.resolve({});
    $rootScope.$digest();

    expect(template).toEqual(jasmine.objectContaining({ html_content: '<p>First</p>', content: 'First' }));
    expect(modified_service.isModified()).toBe(true);
    expect($scope.saving).toBe(false);
    expect(Notification.primary).toHaveBeenCalledWith('Template saved');
  });

  it('keeps the saved template, and the edits unsaved, when the server rejects them', () => {
    edit('<p>{% if 1 %}</p>');
    $scope.saveTemplate();
    saving.reject({ data: { status: 'error', message: { html_content: ['Only field placeholders are supported.'] } } });
    $rootScope.$digest();

    expect(template).toEqual(jasmine.objectContaining({ subject: 'Hello', html_content: '<p>Saved</p>', content: 'Saved' }));
    expect($scope.temp.html_content).toBe('<p>{% if 1 %}</p>');
    expect(modified_service.isModified()).toBe(true);
    expect($scope.saving).toBe(false);
    expect(Notification.error).toHaveBeenCalledWith('Only field placeholders are supported.');
  });

  it('leaves the unsaved-changes flag alone after the page is left', () => {
    edit('<p>{% if 1 %}</p>');
    $scope.saveTemplate();
    $scope.$destroy();
    saving.reject({});
    $rootScope.$digest();

    expect(template.html_content).toBe('<p>Saved</p>');
    expect(modified_service.isModified()).toBe(false);
  });
});
