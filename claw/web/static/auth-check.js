/**
 * Authentication check for CLAW web UI
 * Include this at the top of any page that requires authentication
 */

(function() {
    // Check if we're on a public page
    const publicPages = ['/login.html', '/signup.html', '/forgot-password.html'];
    if (publicPages.some(page => window.location.pathname.endsWith(page))) {
        return; // Don't check auth on public pages
    }

    // Get token from localStorage
    const token = localStorage.getItem('access_token');
    
    if (!token) {
        // No token - redirect to login
        console.log('No auth token found, redirecting to login...');
        window.location.href = '/login.html';
        return;
    }

    // Verify token is valid by calling /auth/me
    fetch('/auth/me', {
        headers: {
            'Authorization': `Bearer ${token}`
        }
    })
    .then(response => {
        if (!response.ok) {
            throw new Error('Token invalid or expired');
        }
        return response.json();
    })
    .then(user => {
        // Token valid - store user info
        console.log('Authenticated as:', user.email);
        window.CLAW_USER = user;
        
        // Dispatch event for other scripts
        window.dispatchEvent(new CustomEvent('claw:authenticated', { detail: user }));
    })
    .catch(error => {
        // Token invalid - clear and redirect
        console.error('Auth check failed:', error);
        localStorage.removeItem('access_token');
        localStorage.removeItem('user');
        localStorage.removeItem('tenant');
        window.location.href = '/login.html';
    });

    // Add logout handler
    window.CLAW_LOGOUT = function() {
        const token = localStorage.getItem('access_token');
        if (token) {
            fetch('/auth/logout', {
                method: 'POST',
                headers: {
                    'Authorization': `Bearer ${token}`
                }
            }).catch(err => console.error('Logout failed:', err));
        }
        
        localStorage.removeItem('access_token');
        localStorage.removeItem('user');
        localStorage.removeItem('tenant');
        window.location.href = '/login.html';
    };

    // Add helper to get auth headers for fetch requests
    window.CLAW_AUTH_HEADERS = function() {
        const token = localStorage.getItem('access_token');
        return token ? { 'Authorization': `Bearer ${token}` } : {};
    };
})();
