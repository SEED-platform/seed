/**
 * SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
 * See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
 *
 * tests that the Notification decorator sanitizes the HTML that angular-ui-notification trusts
 */
describe('The Notification service', () => {
  let $rootScope;
  let $sce;
  let Notification;

  beforeEach(() => {
    module('SEED');
    inject((_$httpBackend_) => {
      _$httpBackend_.whenGET(/^\/static\/seed\/locales\/.*\.json/).respond(200, {});
    });
    inject((_$rootScope_, _$sce_, _Notification_) => {
      $rootScope = _$rootScope_;
      $sce = _$sce_;
      Notification = _Notification_;
    });
  });

  // Resolves a shown notification to the message and title HTML its template binds, then removes it
  const render = (notification) => {
    let rendered;
    notification.then((scope) => {
      rendered = { message: $sce.getTrustedHtml(scope.message), title: $sce.getTrustedHtml(scope.title) };
      scope.kill(true);
    });
    $rootScope.$digest();
    return rendered;
  };

  it('removes scripts and event handlers from string messages', () => {
    expect(render(Notification.error('<b onclick="alert(1)">Saved</b><script>alert(2)</script>')).message).toBe('<b>Saved</b>');
  });

  it('keeps the simple markup used by existing notifications', () => {
    const message = 'Error<br><a href="#/analyses">Click here</a>';
    expect(render(Notification.primary(message)).message).toBe(message);
  });

  it('sanitizes the message and title of notification objects', () => {
    const rendered = render(Notification({ message: '<a href="javascript:alert(1)">Profile</a>', title: '<i onmouseover="alert(1)">Title</i>' }, 'warning'));
    expect(rendered.message).toBe('<a>Profile</a>');
    expect(rendered.title).toBe('<i>Title</i>');
  });
});
