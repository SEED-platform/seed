/**
 * SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
 * See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
 */
describe('controller: organization_settings_controller', () => {
  // globals set up and used in each test scenario
  let controller;
  let ctrl_scope;
  let mock_organization_service;
  let mock_meters_service;
  let mock_salesforce_config_service;
  let mock_notification;
  let mock_modified_service;
  let q;

  beforeEach(() => {
    module('SEED');
    inject((_$httpBackend_) => {
      _$httpBackend_.whenGET(/^\/static\/seed\/locales\/.*\.json/).respond(200, {});
      _$httpBackend_.whenGET('/api/v3/audit_template/report_types/').respond(200, { status: 'success', data: [] });
    });
    inject(($controller, $rootScope, $uibModal, $q, organization_service, meters_service, salesforce_config_service, Notification, modified_service) => {
      controller = $controller;
      ctrl_scope = $rootScope.$new();
      q = $q;

      mock_organization_service = organization_service;
      mock_meters_service = meters_service;
      mock_salesforce_config_service = salesforce_config_service;
      mock_notification = Notification;
      mock_modified_service = modified_service;

      spyOn(mock_organization_service, 'save_org_settings').and.callFake(() => $q.resolve({ status: 'success' }));

      spyOn(mock_meters_service, 'valid_energy_types_units').and.callFake(() => $q.resolve({ status: 'success' }));
    });
  });

  const default_property_columns = [
    {
      id: 500,
      name: 'test',
      organization_id: 4,
      table_name: 'TaxLotState',
      column_name: 'test'
    },
    {
      id: 501,
      name: 'test',
      organization_id: 4,
      table_name: 'PropertyState',
      column_name: 'test'
    }
  ];

  // a Salesforce config from before the upgrade to OAuth 2.0 Client Credentials: it has no credentials
  const default_salesforce_configs = () => [
    {
      id: 1,
      organization_id: 4,
      unique_benchmark_id_fieldname: 'Salesforce_Benchmark_ID__c',
      my_domain_url: null,
      consumer_key: null,
      consumer_secret_configured: false
    }
  ];

  // this is outside the beforeEach so it can be configured by each unit test
  function create_settings_controller(property_columns = default_property_columns, salesforce_configs_payload = default_salesforce_configs()) {
    controller('organization_settings_controller', {
      $scope: ctrl_scope,
      all_columns: {
        fields: [
          { checked: false, title: 'PM Property ID', sort_column: 'pm_property_id' },
          { checked: false, title: 'G', sort_column: 'g' },
          { checked: false, title: 'Gross Floor Area', sort_column: 'gross_floor_area' }
        ]
      },
      organization_payload: {
        organization: {
          name: 'my org', id: 4, default_reports_x_axis_options: [], default_reports_y_axis_options: [], bb_salesforce_enabled: false
        }
      },
      query_threshold_payload: {
        query_threshold: 10
      },
      shared_fields_payload: {
        shared_fields: [
          {
            title: 'PM Property ID',
            sort_column: 'pm_property_id'
          }
        ],
        public_fields: [
          {
            title: 'Gross Floor Area',
            sort_column: 'gross_floor_area'
          }
        ]
      },
      auth_payload: {
        auth: {
          is_owner: true,
          is_parent_org_owner: false
        }
      },
      cycles_payload: [
        {
          status: 'success',
          cycles: [
            {
              id: 1,
              name: 'Cycle 1',
              organization_id: 4,
              start_date: '2023-01-01',
              end_date: '2023-12-31',
              default: true
            }
          ]
        }
      ],
      labels_payload: [
        {
          id: 47,
          name: 'Add to Salesforce',
          organization_id: 4
        }
      ],
      salesforce_mappings_payload: [],
      salesforce_configs_payload,
      bb_salesforce_configs_payload: {},
      audit_template_configs_payload: [],
      property_column_names: { column_name: 'test', display_name: 'test' },
      taxlot_column_names: { column_name: 'test', display_name: 'test' },
      property_columns,
      facilities_plans: []
    });
  }

  /**
   * Test scenarios
   */

  it('should accepts its payload', () => {
    // arrange
    create_settings_controller();

    // act
    ctrl_scope.$digest();
    ctrl_scope.save_settings();
    ctrl_scope.$digest();

    // assertions
    expect(ctrl_scope.org).toEqual({
      bb_salesforce_enabled: false,
      name: 'my org',
      id: 4,
      default_reports_x_axis_options: [],
      default_reports_y_axis_options: []
      // query_threshold: 10
    });
    expect(mock_organization_service.save_org_settings).toHaveBeenCalledWith(ctrl_scope.org);
    expect(mock_meters_service.valid_energy_types_units).toHaveBeenCalled();
    expect(ctrl_scope.settings_updated).toEqual(true);
    // expect(ctrl_scope.fields[0].checked).toEqual(true);
    // expect(ctrl_scope.fields[1].checked).toEqual(false);
    // expect(ctrl_scope.fields[0].title).toEqual('PM Property ID');
  });

  it('should sort the report axis column options by display name', () => {
    // arrange: server order is non-extra-data (including derived) first, then extra data
    create_settings_controller([
      {
        id: 1, displayName: 'Year Built', data_type: 'integer', is_extra_data: false
      },
      {
        id: 2, displayName: 'TotalSiteEnergy', data_type: 'string', derived_column: 3, is_extra_data: false
      },
      {
        id: 3, displayName: 'Address Line 1', data_type: 'string', is_extra_data: false
      },
      {
        id: 4, displayName: 'Building Count', data_type: 'integer', is_extra_data: true
      },
      {
        id: 5, displayName: 'area', data_type: 'area', is_extra_data: true
      }
    ]);

    // act
    ctrl_scope.$digest();

    // assertions
    expect(ctrl_scope.available_x_columns().map((c) => c.displayName)).toEqual(['Address Line 1', 'area', 'Building Count', 'TotalSiteEnergy', 'Year Built']);
    expect(ctrl_scope.available_y_columns().map((c) => c.displayName)).toEqual(['area', 'Building Count', 'TotalSiteEnergy', 'Year Built']);
    // the original column order is left unchanged
    expect(ctrl_scope.columns.map((c) => c.id)).toEqual([1, 2, 3, 4, 5]);
  });

  describe('Salesforce config', () => {
    const credentials = {
      my_domain_url: 'https://example.my.salesforce.com',
      consumer_key: 'consumer-key'
    };
    const saved_config = {
      ...default_salesforce_configs()[0],
      ...credentials,
      consumer_secret_configured: true
    };

    beforeEach(() => {
      spyOn(mock_salesforce_config_service, 'get_salesforce_configs').and.callFake(() => q.resolve([angular.copy(saved_config)]));
      spyOn(mock_notification, 'error');
      // inherited from the menu controller
      ctrl_scope.deployment = { integrations: { salesforce: true } };
    });

    it('should say that the credentials must be reconfigured until they are complete', () => {
      create_settings_controller();
      ctrl_scope.$digest();

      expect(ctrl_scope.salesforce_credentials_missing()).toBe(true);

      Object.assign(ctrl_scope.conf, credentials);
      expect(ctrl_scope.salesforce_credentials_missing()).toBe(true);

      ctrl_scope.conf.consumer_secret_configured = true;
      expect(ctrl_scope.salesforce_credentials_missing()).toBe(false);
    });

    it('should not ask for credentials without a config or the integration enabled', () => {
      create_settings_controller(default_property_columns, []);
      ctrl_scope.$digest();

      expect(ctrl_scope.salesforce_credentials_missing()).toBe(false);
    });

    it('should send a new consumer secret, but not consumer_secret_configured, and clear the secret after saving', () => {
      spyOn(mock_salesforce_config_service, 'update_salesforce_config').and.callFake(() => q.resolve(angular.copy(saved_config)));
      create_settings_controller();
      ctrl_scope.$digest();

      ctrl_scope.org.salesforce_enabled = true;
      Object.assign(ctrl_scope.conf, credentials, { consumer_secret: 'new-secret' });
      ctrl_scope.save_settings();
      ctrl_scope.$digest();

      const [org_id, config_id, payload] = mock_salesforce_config_service.update_salesforce_config.calls.mostRecent().args;
      expect(org_id).toEqual(4);
      expect(config_id).toEqual(1);
      expect(payload.my_domain_url).toEqual(credentials.my_domain_url);
      expect(payload.consumer_key).toEqual(credentials.consumer_key);
      expect(payload.consumer_secret).toEqual('new-secret');
      expect(Object.keys(payload)).not.toContain('consumer_secret_configured');

      // the reloaded config never contains the secret
      expect(ctrl_scope.conf.consumer_secret).toBeUndefined();
      expect(ctrl_scope.conf.consumer_secret_configured).toBe(true);
      expect(ctrl_scope.salesforce_config_errors).toBeNull();
      expect(ctrl_scope.salesforce_credentials_missing()).toBe(false);
    });

    it('should not flag the config reloaded after saving as an unsaved change', () => {
      spyOn(mock_salesforce_config_service, 'update_salesforce_config').and.callFake(() => q.resolve(angular.copy(saved_config)));
      create_settings_controller();
      ctrl_scope.$digest();

      ctrl_scope.org.salesforce_enabled = true;
      Object.assign(ctrl_scope.conf, credentials, { consumer_secret: 'new-secret' });
      ctrl_scope.$digest();
      expect(mock_modified_service.isModified()).toBe(true);

      ctrl_scope.save_settings();
      ctrl_scope.$digest();
      expect(ctrl_scope.conf.consumer_secret).toBeUndefined();
      expect(mock_modified_service.isModified()).toBe(false);

      // later edits are still flagged
      ctrl_scope.conf.consumer_key = 'another-key';
      ctrl_scope.$digest();
      expect(mock_modified_service.isModified()).toBe(true);
    });

    it('should not save the config when Salesforce is disabled on the deployment', () => {
      spyOn(mock_salesforce_config_service, 'update_salesforce_config');
      spyOn(mock_salesforce_config_service, 'new_salesforce_config');
      ctrl_scope.deployment = { integrations: { salesforce: false } };
      create_settings_controller(default_property_columns, []);
      ctrl_scope.$digest();

      ctrl_scope.org.salesforce_enabled = true;
      ctrl_scope.save_settings();
      ctrl_scope.$digest();

      expect(mock_salesforce_config_service.update_salesforce_config).not.toHaveBeenCalled();
      expect(mock_salesforce_config_service.new_salesforce_config).not.toHaveBeenCalled();
      expect(mock_notification.error).not.toHaveBeenCalled();
      expect(ctrl_scope.settings_updated).toBe(true);
    });

    it('should leave out a blank consumer secret to keep the saved one', () => {
      spyOn(mock_salesforce_config_service, 'update_salesforce_config').and.callFake(() => q.resolve(angular.copy(saved_config)));
      create_settings_controller(default_property_columns, [angular.copy(saved_config)]);
      ctrl_scope.$digest();

      ctrl_scope.org.salesforce_enabled = true;
      ctrl_scope.conf.consumer_secret = '';
      ctrl_scope.save_settings();
      ctrl_scope.$digest();

      const payload = mock_salesforce_config_service.update_salesforce_config.calls.mostRecent().args[2];
      expect(Object.keys(payload)).not.toContain('consumer_secret');
      expect(Object.keys(payload)).not.toContain('consumer_secret_configured');
    });

    it('should create a config without sending a blank consumer secret', () => {
      spyOn(mock_salesforce_config_service, 'new_salesforce_config').and.callFake(() => q.resolve(angular.copy(saved_config)));
      create_settings_controller(default_property_columns, []);
      ctrl_scope.$digest();

      ctrl_scope.org.salesforce_enabled = true;
      Object.assign(ctrl_scope.conf, credentials);
      ctrl_scope.save_settings();
      ctrl_scope.$digest();

      const [org_id, payload] = mock_salesforce_config_service.new_salesforce_config.calls.mostRecent().args;
      expect(org_id).toEqual(4);
      expect(payload).toEqual(credentials);
      expect(ctrl_scope.conf.id).toEqual(1);
    });

    it('should show the field errors of a failed save and keep the entered secret', () => {
      const message = 'Enter the consumer secret again to change the Salesforce My Domain URL or consumer key.';
      // the service resolves a failed request with its response data
      spyOn(mock_salesforce_config_service, 'update_salesforce_config').and.callFake(() => q.resolve({
        status: 'error',
        message: 'Bad Request',
        errors: { consumer_secret: [message], update_at_hour: ['Ensure this value is less than or equal to 23.'] }
      }));
      create_settings_controller(default_property_columns, [angular.copy(saved_config)]);
      ctrl_scope.$digest();

      ctrl_scope.org.salesforce_enabled = true;
      ctrl_scope.conf.consumer_key = 'changed-key';
      ctrl_scope.conf.consumer_secret = 'typed-secret';
      ctrl_scope.save_settings();
      ctrl_scope.$digest();

      expect(ctrl_scope.salesforce_config_errors).toEqual({
        message: 'Bad Request',
        fields: { consumer_secret: [message] },
        messages: ['update_at_hour: Ensure this value is less than or equal to 23.']
      });
      expect(mock_notification.error).toHaveBeenCalled();
      expect(mock_notification.error.calls.mostRecent().args[0].message).toContain(message);
      expect(mock_salesforce_config_service.get_salesforce_configs).not.toHaveBeenCalled();
      expect(ctrl_scope.conf.consumer_secret).toEqual('typed-secret');
    });

    it('should show the message of a failed save without field errors', () => {
      spyOn(mock_salesforce_config_service, 'update_salesforce_config').and.callFake(() => q.resolve({
        status: 'error',
        message: 'the selected indication label does not belong to this organization'
      }));
      create_settings_controller();
      ctrl_scope.$digest();

      ctrl_scope.org.salesforce_enabled = true;
      ctrl_scope.save_settings();
      ctrl_scope.$digest();

      expect(ctrl_scope.salesforce_config_errors).toEqual({
        message: 'the selected indication label does not belong to this organization',
        fields: {},
        messages: []
      });
    });

    it('should test the connection with only the entered credentials', () => {
      spyOn(mock_salesforce_config_service, 'salesforce_connection').and.callFake(() => q.resolve({ status: 'success' }));
      create_settings_controller();
      ctrl_scope.$digest();

      Object.assign(ctrl_scope.conf, credentials, { consumer_secret: 'typed-secret' });
      ctrl_scope.test_connection();
      ctrl_scope.$digest();

      expect(mock_salesforce_config_service.salesforce_connection).toHaveBeenCalledWith(4, { ...credentials, consumer_secret: 'typed-secret' });
      expect(ctrl_scope.test_sf).toEqual('success');
    });

    it('should show the message of a failed connection test', () => {
      const message = 'Salesforce rejected the consumer key or consumer secret.';
      spyOn(mock_salesforce_config_service, 'salesforce_connection').and.callFake(() => q.reject({ status: 400, data: { status: 'error', message } }));
      create_settings_controller();
      ctrl_scope.$digest();

      ctrl_scope.test_connection();
      ctrl_scope.$digest();

      expect(ctrl_scope.test_sf).toEqual('error');
      expect(ctrl_scope.test_sf_msg).toEqual(message);
    });
  });
  // it('should select all', function() {
  //     // arrange
  //     create_settings_controller();

  //     // act
  //     ctrl_scope.$digest();
  //     ctrl_scope.controls.select_all = true;
  //     ctrl_scope.select_all_clicked();
  //     ctrl_scope.$digest();

  //     // assertions
  //     expect(ctrl_scope.infinite_fields[0].checked).toEqual(true);
  // });
});
