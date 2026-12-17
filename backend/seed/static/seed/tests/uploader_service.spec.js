/**
 * SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
 * See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
 */
describe('service: uploader_service', () => {
  let $httpBackend;
  let $timeout;
  let uploader_service;

  beforeEach(() => {
    module('SEED');
    inject((_$httpBackend_, _$timeout_, _uploader_service_) => {
      $httpBackend = _$httpBackend_;
      $timeout = _$timeout_;
      uploader_service = _uploader_service_;
      // Requests and translations that the app loads on startup
      $httpBackend.whenGET(/^(?!\/api\/v3\/progress\/)/).respond({});
    });
  });

  // Responds to each poll in turn, then returns the callbacks
  const poll = (...responses) => {
    const success = jasmine.createSpy('success');
    const failure = jasmine.createSpy('failure');
    const remaining = [...responses];
    $httpBackend.whenGET('/api/v3/progress/key/').respond(() => [200, remaining.shift()]);
    uploader_service.check_progress_loop('key', 0, 1, success, failure, {});
    responses.forEach(() => {
      $httpBackend.flush();
      $timeout.flush(750);
    });
    return { success, failure };
  };

  it('should wait for the final status instead of 100%', () => {
    const { success, failure } = poll({ status: 'running', progress: 100 }, { status: 'waiting', progress: 0 });
    expect(success).not.toHaveBeenCalled();
    expect(failure).not.toHaveBeenCalled();
  });

  it('should fail with the final status "error"', () => {
    const success = jasmine.createSpy('success');
    const failure = jasmine.createSpy('failure');
    $httpBackend.whenGET('/api/v3/progress/key/').respond({ status: 'error', progress: 100 });
    uploader_service.check_progress_loop('key', 0, 1, success, failure, {});
    $httpBackend.flush();
    expect(success).not.toHaveBeenCalled();
    expect(failure).toHaveBeenCalledTimes(1);
  });

  ['success', 'warning'].forEach((status) => {
    it(`should succeed with the final status "${status}"`, () => {
      const { success, failure } = poll({ status: 'running', progress: 100 }, { status, progress: 100 });
      expect(success).toHaveBeenCalledTimes(1);
      expect(failure).not.toHaveBeenCalled();
    });
  });
});
