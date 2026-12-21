/**
 * SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
 * See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
 */
angular.module('SEED.controller.email_templates_modal', []).controller('email_templates_modal_controller', [
  '$scope',
  'Notification',
  'postoffice_service',
  '$uibModalInstance',
  'action',
  'data',
  'org_id',
  // eslint-disable-next-line func-names
  function ($scope, Notification, postoffice_service, $uibModalInstance, action, data, org_id) {
    $scope.action = action;
    $scope.data = data;
    $scope.org_id = org_id;

    $scope.rename_template = () => {
      if (!$scope.disabled()) {
        const { id } = $scope.data;
        const template = _.omit($scope.data, 'id');
        template.name = $scope.newName;
        postoffice_service
          .update_template(id, template, $scope.org_id)
          .then((result) => {
            $uibModalInstance.close(result.name);
          })
          .catch((response) => {
            // e.g., the template has syntax other than field placeholders, which must be fixed before it's saved
            Notification.error(postoffice_service.error_message(response, 'Error renaming the template'));
            $uibModalInstance.dismiss();
          });
      }
    };

    $scope.remove_template = () => {
      postoffice_service
        .remove_template($scope.data.id, $scope.org_id)
        .then(() => {
          $uibModalInstance.close();
        })
        .catch(() => {
          $uibModalInstance.dismiss();
        });
    };

    $scope.new_template = () => {
      if (!$scope.disabled()) {
        postoffice_service
          .new_template({
            name: $scope.newName,
            organization_id: $scope.org_id
          })
          .then((result) => {
            $uibModalInstance.close(result);
          });
      }
    };

    $scope.disabled = () => {
      if ($scope.action === 'rename') {
        return _.isEmpty($scope.newName) || $scope.newName === $scope.data.name;
      }
      if ($scope.action === 'new') {
        return _.isEmpty($scope.newName);
      }
    };

    $scope.cancel = () => {
      $uibModalInstance.dismiss();
    };
  }
]);
