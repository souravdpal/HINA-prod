// Mobile navigation toggle
document.addEventListener('DOMContentLoaded', function () {
    const menuToggle = document.querySelector('.menu-toggle');
    const navLinks = document.querySelector('.nav-links');

    menuToggle.addEventListener('click', () => {
        navLinks.classList.toggle('show');
    });

    // Set current year in footer
    document.getElementById('year').textContent = new Date().getFullYear();

    // Simple form handling (replace with real backend)
    const form = document.getElementById('contact-form');
    form.addEventListener('submit', function (e) {
        e.preventDefault();
        alert('Thank you for your message! This is a placeholder action.');
        form.reset();
    });
});
