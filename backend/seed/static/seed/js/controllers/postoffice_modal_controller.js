/**
 * SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
 * See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

 * Controller for the postoffice modal window.
 * The selected Property IDs or Tax Lot IDs are passed into 'inventory_id', identified by
 * inventory_type="properties" or inventory_type="taxlots"
 */
angular.module('SEED.controller.postoffice_modal', []).controller('postoffice_modal_controller', [
  '$scope',
  '$uibModalInstance',
  'Notification',
  'postoffice_service',
  'property_states',
  'taxlot_states',
  'inventory_type',
  // eslint-disable-next-line func-names
  function ($scope, $uibModalInstance, Notification, postoffice_service, property_states, taxlot_states, inventory_type) {
    $scope.loading = false;
    $scope.available_templates = [];

    postoffice_service.get_templates().then((templates) => {
      $scope.available_templates = templates;
    });
    $scope.cancel = () => {
      $uibModalInstance.dismiss('cancel');
    };

    // Method for passing selected template name, state ids, and inventory type into postoffice_service's 'send_templated_email()'
    $scope.send_templated_email = (template_id) => {
      const inventory_id = property_states.length > 0 ? property_states : taxlot_states;
      postoffice_service
        .send_templated_email(template_id, inventory_id, inventory_type)
        .then((result) => {
          $uibModalInstance.close(result);
        })
        // keep the modal open, e.g., to choose a template that only has field placeholders
        .catch((response) => Notification.error(postoffice_service.error_message(response, 'Error sending the emails')));
    };
  }
]);
