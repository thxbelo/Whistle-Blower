/**
 * Whistle Blower Admin - Custom JS
 * Adds a prominent logout button and password reset link to the Jazzmin admin navbar
 */
(function() {
    'use strict';

    document.addEventListener('DOMContentLoaded', function() {
        // Find the navbar-nav ml-auto (right side of navbar)
        var rightNav = document.querySelector('#jazzy-navbar .navbar-nav.ml-auto');
        if (!rightNav) return;

        // Get the CSRF token
        var csrfToken = '';
        var csrfInput = document.querySelector('[name=csrfmiddlewaretoken]');
        if (csrfInput) {
            csrfToken = csrfInput.value;
        } else {
            var cookies = document.cookie.split(';');
            for (var i = 0; i < cookies.length; i++) {
                var cookie = cookies[i].trim();
                if (cookie.startsWith('csrftoken=')) {
                    csrfToken = cookie.substring('csrftoken='.length);
                    break;
                }
            }
        }

        // Add password reset link to the user dropdown menu
        var userMenu = document.getElementById('jazzy-usermenu');
        if (userMenu) {
            var changePasswordLink = userMenu.querySelector('a[href*="password_change"]');
            if (changePasswordLink) {
                var divider = document.createElement('div');
                divider.className = 'dropdown-divider';

                var resetLink = document.createElement('a');
                resetLink.href = '/accounts/password_reset/';
                resetLink.className = 'dropdown-item';
                resetLink.innerHTML = '<i class="fas fa-envelope mr-2"></i> Reset Password via Email';

                changePasswordLink.parentNode.insertBefore(divider, changePasswordLink.nextSibling);
                divider.parentNode.insertBefore(resetLink, divider.nextSibling);
            }
        }

        // Create the logout button as a nav item
        var logoutLi = document.createElement('li');
        logoutLi.className = 'nav-item';
        logoutLi.style.display = 'flex';
        logoutLi.style.alignItems = 'center';
        logoutLi.style.marginLeft = '8px';

        var logoutForm = document.createElement('form');
        logoutForm.method = 'post';
        logoutForm.action = '/admin/logout/';
        logoutForm.style.display = 'inline';

        var csrfField = document.createElement('input');
        csrfField.type = 'hidden';
        csrfField.name = 'csrfmiddlewaretoken';
        csrfField.value = csrfToken;
        logoutForm.appendChild(csrfField);

        var logoutBtn = document.createElement('button');
        logoutBtn.type = 'submit';
        logoutBtn.className = 'custom-admin-logout-btn';
        logoutBtn.innerHTML = '<i class="fas fa-sign-out-alt"></i> Log Out';
        logoutBtn.title = 'Log Out';
        logoutForm.appendChild(logoutBtn);

        logoutLi.appendChild(logoutForm);
        rightNav.appendChild(logoutLi);
    });
})();
